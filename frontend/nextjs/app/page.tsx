"use client";

import { useRef, useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import { useWebSocket } from '@/hooks/useWebSocket';
import type { ResearchSnapshot } from '@/hooks/useWebSocket';
import { useResearchHistoryContext } from '@/hooks/ResearchHistoryContext';
import { startLanggraphResearch } from '../components/Langgraph/Langgraph';
import { buildBackendUrl, resolveBackendHost } from '../helpers/backendUrl';
import findDifferences from '../helpers/findDifferences';
import { Data, ChatBoxSettings, QuestionData, ChatMessage, ChatData, ResearchSessionContext } from '../types/data';
import { consumePendingContinueRequest, resolveRunSessionContext } from '../helpers/researchSession';
import { getConversationId } from '../helpers/conversationId';
import {
  createLanggraphResearchId,
  fetchLanggraphReusePayload,
  submitLanggraphSnapshot,
} from '../helpers/langgraphTaskMemory';
import ContinueResearchButton from '../components/research/ContinueResearchButton';
import { preprocessOrderedData } from '../utils/dataProcessing';
import { toast } from "react-hot-toast";
import { DEFAULT_CHAT_BOX_SETTINGS, normalizeChatBoxSettings } from "@/config/researchOptions";

import { useIsMobile } from "@/hooks/useIsMobile";
import DesktopShell from "@/components/desktop/DesktopShell";
import DesktopHome, { DesktopRecent } from "@/components/desktop/DesktopHome";
import DesktopReport from "@/components/desktop/DesktopReport";

// Import the mobile components
import MobileShell from "@/components/mobile/MobileShell";
import MobileHome from "@/components/mobile/MobileHome";
import MobileReport from "@/components/mobile/MobileReport";

export default function Home() {
  const router = useRouter();
  const [promptValue, setPromptValue] = useState("");
  const [chatPromptValue, setChatPromptValue] = useState("");
  const [showResult, setShowResult] = useState(false);
  const [answer, setAnswer] = useState("");
  const [loading, setLoading] = useState(false);
  const [isInChatMode, setIsInChatMode] = useState(false);
  const [chatBoxSettings, setChatBoxSettings] = useState<ChatBoxSettings>(DEFAULT_CHAT_BOX_SETTINGS);
  const settingsLoadedRef = useRef(false);
  const skipNextSettingsSaveRef = useRef(false);
  const [settingsReady, setSettingsReady] = useState(false);

  useEffect(() => {
    const savedSettings = localStorage.getItem('chatBoxSettings');
    if (savedSettings) {
      try {
        setChatBoxSettings(normalizeChatBoxSettings(JSON.parse(savedSettings)));
        skipNextSettingsSaveRef.current = true;
      } catch (error) {
        console.error('Error parsing saved settings:', error);
        toast.error('本地研究设置已损坏，已改用默认设置；研究记录未受影响。');
      }
    }
    settingsLoadedRef.current = true;
    setSettingsReady(true);
  }, []);
  const [question, setQuestion] = useState("");
  const [orderedData, setOrderedData] = useState<Data[]>([]);
  const [, setShowHumanFeedback] = useState(false);
  const [, setQuestionForHuman] = useState<string | false>(false);
  const [allLogs, setAllLogs] = useState<any[]>([]);
  const [isStopped, setIsStopped] = useState(false);
  const mainContentRef = useRef<HTMLDivElement>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [currentResearchId, setCurrentResearchId] = useState<string | null>(null);
  const [currentSessionId, setCurrentSessionId] = useState<string | null>(null);
  const [currentReportType, setCurrentReportType] = useState("");
  const [currentResearchStored, setCurrentResearchStored] = useState(false);
  const [isProcessingChat, setIsProcessingChat] = useState(false);
  const isMobile = useIsMobile();

  const { 
    history, 
    saveResearch, 
    updateResearch,
    getResearchById, 
    deleteResearch,
    addChatMessage,
    getChatMessages
  } = useResearchHistoryContext();

  const startingRef = useRef(false);
  const completedRunIdsRef = useRef<Set<string | number>>(new Set());
  const langgraphStopRef = useRef(false);
  const chatAbortRef = useRef<AbortController | null>(null);

  const handleResearchComplete = async (snapshot: ResearchSnapshot) => {
    startingRef.current = false;
    if (completedRunIdsRef.current.has(snapshot.runId)) {
      return;
    }
    completedRunIdsRef.current.add(snapshot.runId);

    if (!snapshot.answer.trim()) {
      toast.error('研究已结束，但没有收到报告正文');
      return;
    }

    try {
      const saved = await saveResearch(
        snapshot.question,
        snapshot.answer,
        snapshot.orderedData,
        snapshot.reportType,
        snapshot.researchId,
        {
          sessionId: snapshot.sessionId,
          ...(snapshot.parentResearchId ? { parentResearchId: snapshot.parentResearchId } : {}),
        }
      );
      setCurrentResearchId(saved.id);
      setCurrentSessionId(snapshot.sessionId || saved.id);
      setCurrentResearchStored(saved.storedOnServer);
      setCurrentReportType(snapshot.reportType || "");
      setIsInChatMode(true);
    } catch (error) {
      console.error('Error saving completed research:', error);
      toast.error('报告保存失败，当前内容仍保留在页面中');
    }
  };

  const handleResearchError = (message: string) => {
    startingRef.current = false;
    toast.error(message);
  };

  const handleResearchWarning = (message: string) => {
    toast(message);
  };

  const {
    initializeWebSocket,
    stopResearch,
    status: researchStatus,
  } = useWebSocket(
    setOrderedData,
    setAnswer,
    setLoading,
    setShowHumanFeedback,
    setQuestionForHuman,
    {
      onComplete: handleResearchComplete,
      onError: handleResearchError,
      onWarning: handleResearchWarning,
    }
  );

  useEffect(() => {
    if (
      researchStatus === 'completed' ||
      researchStatus === 'failed' ||
      researchStatus === 'disconnected' ||
      researchStatus === 'stopped'
    ) {
      startingRef.current = false;
    }
  }, [researchStatus]);

  const handleChat = async (message: string) => {
    if (isProcessingChat) return;
    const resolution = resolveBackendHost();
    if (resolution.error) {
      toast.error(resolution.error);
      return;
    }
    const chatUrl = buildBackendUrl(resolution.host, '/api/chat');

    setShowResult(true);
    setIsProcessingChat(true);
    setChatPromptValue("");
    
    // Create a user message
    const userMessage: ChatMessage = {
      role: 'user',
      content: message,
      timestamp: Date.now()
    };
    
    // Add question to display in research results immediately
    const questionData: QuestionData = { type: 'question', content: message };
    setOrderedData(prevOrder => [...prevOrder, questionData]);
    
    // Store the user message before inference so message order is deterministic.
    if (currentResearchId) {
      try {
        await addChatMessage(currentResearchId, userMessage);
      } catch (error) {
        console.error('Error adding chat message to history:', error);
      }
    }
    
    try {
      let chatMessages: { role: string; content: string }[] = [];
      
      if (currentResearchId) {
        // If we have a research ID, get all messages from history
        chatMessages = getChatMessages(currentResearchId);
      }
      
      // Format messages to ensure they only contain role and content properties
      const formattedMessages = [...chatMessages, userMessage].map(msg => ({
        role: msg.role,
        content: msg.content
      }));
      
      // Call the chat API
      // 停止时必须能真正中断在途追问，否则响应回来还会覆盖已停止的内容
      const controller = new AbortController();
      chatAbortRef.current = controller;
      const conversationId = getConversationId(currentResearchId);
      const response = await fetch(chatUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          report: answer || "",
          messages: formattedMessages,
          ...(currentResearchId ? { research_id: currentResearchId } : {}),
          ...(conversationId ? { conversation_id: conversationId } : {}),
        }),
        signal: controller.signal,
      });
      
      const data = await response.json().catch(() => ({}));
      if (!response.ok || data.error) {
        throw new Error(data.error || `追问请求失败：${response.status}`);
      }
      
      if (data.response) {
        // Check if response contains valid content
        if (!data.response.content) {
          console.error('Response content is null or empty');
          // Show error message in results
          setOrderedData(prevOrder => [...prevOrder, { 
            type: 'chat', 
            content: '抱歉，我无法生成有效的回复。请重新提问。'
          }]);
        } else {
          // Add AI response to chat history asynchronously
          if (currentResearchId) {
            try {
              await addChatMessage(currentResearchId, data.response);
            } catch (error) {
              console.error('Error adding AI response to history:', error);
            }
          }
          
          // Add response to display in research results
          setOrderedData(prevOrder => {
            return [...prevOrder, { 
              type: 'chat', 
              content: data.response.content,
              metadata: data.response.metadata
            }];
          });
        }
        
        // Explicitly enable chat mode after getting a response
        if (!isInChatMode) {
          setIsInChatMode(true);
        }
      } else {
        // Show error message
        setOrderedData(prevOrder => [...prevOrder, { 
          type: 'chat', 
          content: '抱歉，出了点问题，请重试。'
        }]);
      }
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') {
        // 用户主动停止，不算失败，也不往对话里塞错误气泡
        return;
      }
      console.error('Error during chat:', error);
      toast.error('追问失败，请稍后重试。');
      
      // Add error message to display
      setOrderedData(prevOrder => [...prevOrder, { 
        type: 'chat', 
        content: '抱歉，处理你的请求时出错，请重试。'
      }]);
    } finally {
      chatAbortRef.current = null;
      setLoading(false);
      setIsProcessingChat(false);
    }
  };

  const handleDisplayResult = async (newQuestion: string, sessionContext?: ResearchSessionContext) => {
    const questionText = newQuestion.trim();
    if (!questionText || startingRef.current || loading) {
      return;
    }
    startingRef.current = true;

    let apiVariables: Record<string, unknown> = {};
    try {
      apiVariables = JSON.parse(localStorage.getItem('apiVariables') || '{}');
    } catch (error) {
      console.warn('Failed to parse apiVariables:', error);
    }
    const langgraphHostUrl = typeof apiVariables.LANGGRAPH_HOST_URL === 'string'
      ? apiVariables.LANGGRAPH_HOST_URL
      : '';
    const willUseLanggraph = chatBoxSettings.report_type === 'multi_agents' && Boolean(langgraphHostUrl);

    if (!willUseLanggraph) {
      const resolution = resolveBackendHost();
      if (resolution.error) {
        startingRef.current = false;
        toast.error(resolution.error);
        return;
      }

      const source = chatBoxSettings.report_source;
      if (source === 'local' || source === 'hybrid') {
        try {
          const response = await fetch(buildBackendUrl(resolution.host, '/files/'), { cache: 'no-store' });
          const data = await response.json().catch(() => ({}));
          if (!response.ok) {
            throw new Error(data.detail || data.message || `HTTP ${response.status}`);
          }
          const documents = Array.isArray(data.files) ? data.files : [];
          if (documents.length === 0) {
            startingRef.current = false;
            toast.error(
              source === 'local'
                ? '文档库为空：请先上传至少一份文档，再开始本地研究。'
                : '文档库为空：混合研究需要至少一份文档，请先上传。'
            );
            return;
          }
        } catch (error) {
          startingRef.current = false;
          toast.error('无法读取文档库，请稍后重试。');
          return;
        }
      }
    }

    // Exit chat mode when starting a new research
    setIsInChatMode(false);
    setShowResult(true);
    setLoading(true);
    setQuestion(questionText);
    setPromptValue("");
    setAnswer("");
    setCurrentResearchId(null); // Reset current research ID for new research
    setCurrentSessionId(null);
    setCurrentResearchStored(false);
    setCurrentReportType(chatBoxSettings.report_type);
    setIsStopped(false);
    setOrderedData([{ type: 'question', content: questionText } as QuestionData]);

    const settingsSnapshot: ChatBoxSettings = {
      ...chatBoxSettings,
      domains: [...(chatBoxSettings.domains || [])],
    };

    if (willUseLanggraph) {
      langgraphStopRef.current = false;
      const langgraphRunId = `langgraph-${Date.now()}`;
      const researchId = createLanggraphResearchId();
      const session = resolveRunSessionContext(researchId, sessionContext);
      let backendHost = '';
      try {
        const resolution = resolveBackendHost();
        if (!resolution.error) {
          backendHost = resolution.host;
        }
      } catch (error) {
        console.warn('解析后端地址失败，LangGraph 路径按无复用载荷继续：', error);
      }
      const reusePayload = backendHost
        ? await fetchLanggraphReusePayload(backendHost, {
            sessionId: session.sessionId,
            parentResearchId: session.parentResearchId,
            excludeResearchId: researchId,
          })
        : null;
      try {
        const { streamResponse, host, thread_id } = await startLanggraphResearch(
          questionText,
          chatBoxSettings.report_source,
          langgraphHostUrl,
          {
            researchId,
            sessionId: session.sessionId,
            parentResearchId: session.parentResearchId,
            reusePayload,
          }
        );
        const langsmithGuiLink = `https://smith.langchain.com/studio/thread/${thread_id}?baseUrl=${host}`;
        const collectedData: Data[] = [
          { type: 'question', content: questionText } as QuestionData,
          { type: 'langgraphButton', link: langsmithGuiLink },
        ];
        setOrderedData([...collectedData]);

        let previousChunk = null;
        let finalReport = '';
        let finalSnapshot: Record<string, unknown> | null = null;
        for await (const chunk of streamResponse) {
          if (langgraphStopRef.current) break;
          const chunkData =
            chunk && typeof chunk === 'object' && chunk.data && typeof chunk.data === 'object'
              ? (chunk.data as Record<string, unknown>)
              : null;
          if (chunkData) {
            const candidate = chunkData.task_memory;
            if (candidate && typeof candidate === 'object' && !Array.isArray(candidate)) {
              finalSnapshot = candidate as Record<string, unknown>;
            }
          }
          if (chunkData && chunkData.report != null && chunkData.report != "Full report content here") {
            finalReport = String(chunkData.report);
            collectedData.push({ ...chunkData, output: chunkData.report, type: 'report' } as unknown as Data);
            setOrderedData([...collectedData]);
            setAnswer(finalReport);
          } else if (previousChunk && chunkData) {
            const differences = findDifferences(previousChunk, chunk);
            collectedData.push({
              type: 'differences',
              content: 'differences',
              output: JSON.stringify(differences),
            });
            setOrderedData([...collectedData]);
          }
          previousChunk = chunk;
        }

        if (langgraphStopRef.current) {
          setIsStopped(true);
          return;
        }

        if (!finalReport.trim()) {
          toast.error('LangGraph 研究结束，但没有返回报告正文');
          return;
        }

        if (!completedRunIdsRef.current.has(langgraphRunId)) {
          completedRunIdsRef.current.add(langgraphRunId);
          if (backendHost && finalSnapshot) {
            try {
              await submitLanggraphSnapshot(
                backendHost,
                {
                  researchId,
                  sessionId: session.sessionId,
                  parentResearchId: session.parentResearchId,
                },
                finalSnapshot
              );
            } catch (error) {
              console.warn('提交任务记忆快照失败（不影响报告）：', error);
            }
          }
          const saved = await saveResearch(
            questionText,
            finalReport,
            collectedData,
            chatBoxSettings.report_type,
            researchId,
            {
              sessionId: session.sessionId,
              ...(session.parentResearchId ? { parentResearchId: session.parentResearchId } : {}),
            }
          );
          setCurrentResearchId(saved.id);
          setCurrentSessionId(session.sessionId);
          setCurrentResearchStored(saved.storedOnServer);
          setCurrentReportType(chatBoxSettings.report_type);
          setIsInChatMode(true);
        }
      } catch (error) {
        console.error('Error in LangGraph research:', error);
        toast.error('LangGraph 研究失败，请稍后重试。');
      } finally {
        setLoading(false);
        startingRef.current = false;
      }
    } else {
      initializeWebSocket(questionText, settingsSnapshot, sessionContext);
    }
  };

  const pendingResumeHandledRef = useRef(false);

  useEffect(() => {
    if (!settingsReady || pendingResumeHandledRef.current) return;
    pendingResumeHandledRef.current = true;
    const pending = consumePendingContinueRequest();
    if (pending) {
      void handleDisplayResult(pending.question, {
        sessionId: pending.sessionId,
        parentResearchId: pending.parentResearchId,
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [settingsReady]);

  const handleContinueResearch = (nextQuestion: string) => {
    const questionText = nextQuestion.trim();
    if (!questionText || !currentResearchId || loading) return;
    void handleDisplayResult(questionText, {
      sessionId: currentSessionId || currentResearchId,
      parentResearchId: currentResearchId,
    });
  };

  const reset = () => {
    stopResearch();
    langgraphStopRef.current = true;
    chatAbortRef.current?.abort();
    chatAbortRef.current = null;
    startingRef.current = false;

    // Reset UI states
    setShowResult(false);
    setPromptValue("");
    setIsStopped(false);
    setIsInChatMode(false);
    setCurrentResearchId(null); // Reset research ID
    setCurrentSessionId(null);
    setCurrentResearchStored(false);
    setCurrentReportType("");
    setIsProcessingChat(false);
    
    // Clear previous research data
    setQuestion("");
    setAnswer("");
    setOrderedData([]);
    setAllLogs([]);

    // Reset feedback states
    setShowHumanFeedback(false);
    setQuestionForHuman(false);
    setLoading(false);
  };

  /**
   * Stops receiving the current research while keeping already received content.
   * The backend has no cancel confirmation, so this must not be presented as a server-side stop.
   */
  const handleStopResearch = () => {
    langgraphStopRef.current = true;
    chatAbortRef.current?.abort();
    chatAbortRef.current = null;
    stopResearch();
    setLoading(false);
    setIsStopped(true);
    setIsProcessingChat(false);
    startingRef.current = false;
  };

  /**
   * Handles starting a new research
   * - Clears all previous research data and states
   * - Resets UI to initial state
   * - Closes any existing WebSocket connections
   */
  const handleStartNewResearch = () => {
    reset();
    setSidebarOpen(false);
  };

  const handleCopyUrl = () => {
    if (!currentResearchId) return;
    
    const url = `${window.location.origin}/research/${currentResearchId}`;
    navigator.clipboard.writeText(url)
      .then(() => {
        toast.success("URL 已复制到剪贴板！");
      })
      .catch(() => {
        toast.error("复制 URL 失败");
      });
  };

  // Handle selecting a research from history
  const handleSelectResearch = async (id: string) => {
    try {
      const research = await getResearchById(id);
      if (research) {
        // Navigate to the research page instead of loading it here
        router.push(`/research/${id}`);
      }
    } catch (error) {
      console.error('Error selecting research:', error);
      toast.error('无法加载所选研究');
    }
  };

  // Toggle sidebar
  const toggleSidebar = () => {
    setSidebarOpen(!sidebarOpen);
  };

  /**
   * Processes ordered data into logs for display
   * Updates whenever orderedData changes
   */
  useEffect(() => {
    const groupedData = preprocessOrderedData(orderedData);
    const statusReports = ["agent_generated", "starting_research", "planning_research", "error"];
    
    const newLogs = groupedData.reduce((acc: any[], data) => {
      // Process accordion blocks (grouped data)
      if (data.type === 'accordionBlock') {
        const logs = data.items.map((item: any, subIndex: any) => ({
          header: item.content,
          text: item.output,
          metadata: item.metadata,
          key: `${item.type}-${item.content}-${subIndex}`,
        }));
        return [...acc, ...logs];
      } 
      // Process status reports
      else if (statusReports.includes(data.content)) {
        return [...acc, {
          header: data.content,
          text: data.output,
          metadata: data.metadata,
          key: `${data.type}-${data.content}`,
        }];
      }
      return acc;
    }, []);
    
    setAllLogs(newLogs);
  }, [orderedData]);

  // Save chatBoxSettings to localStorage after the initial load
  useEffect(() => {
    if (!settingsLoadedRef.current) return;
    if (skipNextSettingsSaveRef.current) {
      skipNextSettingsSaveRef.current = false;
      return;
    }
    localStorage.setItem('chatBoxSettings', JSON.stringify(chatBoxSettings));
  }, [chatBoxSettings]);

  // 手机与桌面共用同一套处理函数：研究走 WS/LangGraph，追问走 /api/chat
  const mobileContent = showResult ? (
    <MobileReport
      question={question}
      answer={answer}
      orderedData={orderedData}
      allLogs={allLogs}
      chatMessages={currentResearchId ? getChatMessages(currentResearchId) : []}
      loading={loading}
      status={researchStatus}
      reportType={currentReportType}
      isProcessingChat={isProcessingChat}
      onStop={handleStopResearch}
      handleChat={handleChat}
    />
  ) : (
    <MobileHome
      promptValue={promptValue}
      setPromptValue={setPromptValue}
      onStart={handleDisplayResult}
      loading={loading}
      chatBoxSettings={chatBoxSettings}
      setChatBoxSettings={setChatBoxSettings}
      history={history}
      onSelectResearch={handleSelectResearch}
    />
  );

  const mobileActions = (
    <>
      {currentResearchId &&
        (currentResearchStored ? (
          <button className="wm-chip" type="button" onClick={handleCopyUrl}>
            分享
          </button>
        ) : (
          <span className="wm-chip" aria-disabled="true" title="服务器保存失败，报告仅保存在本机">
            仅本机
          </span>
        ))}
      {showResult && currentResearchId && !loading && (
        <ContinueResearchButton onContinue={handleContinueResearch} buttonClassName="wm-chip" />
      )}
      {showResult && !loading && (
        <button className="wm-chip" type="button" onClick={handleStartNewResearch}>
          新建
        </button>
      )}
    </>
  );

  if (isMobile) {
    return (
      <MobileShell
        history={history}
        active={showResult ? "report" : "home"}
        breadcrumb={showResult ? "报告阅读" : "研究工作台"}
        title={showResult ? question || "研究报告" : "研究工作台"}
        onNewResearch={handleStartNewResearch}
        onGoHome={handleStartNewResearch}
        onSelectResearch={handleSelectResearch}
        onDeleteResearch={deleteResearch}
        chatBoxSettings={chatBoxSettings}
        setChatBoxSettings={setChatBoxSettings}
        actions={mobileActions}
        scroll={!showResult}
      >
        {mobileContent}
      </MobileShell>
    );
  }

  const desktopActions = (
    <>
      {loading && (
        <button className="wd-pill" data-tone="danger" type="button" onClick={handleStopResearch}>
          停止接收
        </button>
      )}
      {currentResearchId && (
        currentResearchStored ? (
          <button className="wd-pill" type="button" onClick={handleCopyUrl}>
            分享
          </button>
        ) : (
          <span className="wd-pill" aria-disabled="true" title="服务器保存失败，报告仅保存在本机">
            仅保存在本机
          </span>
        )
      )}
      {showResult && currentResearchId && !loading && (
        <ContinueResearchButton onContinue={handleContinueResearch} buttonClassName="wd-pill" />
      )}
      {showResult && !loading && (
        <button className="wd-pill" data-tone="solid" type="button" onClick={handleStartNewResearch}>
          新建研究
        </button>
      )}
    </>
  );

  const chatMessages = currentResearchId ? getChatMessages(currentResearchId) : [];

  return (
    <DesktopShell
      history={history}
      active={showResult ? "report" : "home"}
      breadcrumb={showResult ? "报告阅读" : "研究工作台"}
      onNewResearch={handleStartNewResearch}
      onGoHome={() => {
        if (showResult) {
          handleStartNewResearch();
        } else {
          window.scrollTo({ top: 0, behavior: "smooth" });
        }
      }}
      onSelectResearch={handleSelectResearch}
      onOpenHistory={() => {
        if (showResult) {
          router.push("/");
          return;
        }
        document.getElementById("wd-recent")?.scrollIntoView({ behavior: "smooth" });
      }}
      chatBoxSettings={chatBoxSettings}
      setChatBoxSettings={setChatBoxSettings}
      actions={desktopActions}
      variant={showResult ? "report" : "home"}
      footer={
        !showResult ? (
          <DesktopRecent
            history={history}
            onSelectResearch={handleSelectResearch}
            onDeleteResearch={deleteResearch}
          />
        ) : undefined
      }
    >
      {!showResult ? (
        <DesktopHome
          promptValue={promptValue}
          setPromptValue={setPromptValue}
          onStart={handleDisplayResult}
          loading={loading}
          chatBoxSettings={chatBoxSettings}
          setChatBoxSettings={setChatBoxSettings}
        />
      ) : (
        <DesktopReport
          question={question}
          answer={answer}
          orderedData={orderedData}
          allLogs={allLogs}
          chatMessages={chatMessages}
          chatBoxSettings={chatBoxSettings}
          loading={loading}
          status={researchStatus}
          reportType={currentReportType}
          isProcessingChat={isProcessingChat}
          onBack={handleStartNewResearch}
          onStop={handleStopResearch}
          handleChat={handleChat}
        />
      )}
    </DesktopShell>
  );
}