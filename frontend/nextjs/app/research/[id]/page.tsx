"use client";

import React, { useEffect, useState, useRef } from "react";
import { useRouter } from "next/navigation";
import { useResearchHistoryContext } from "@/hooks/ResearchHistoryContext";
import { preprocessOrderedData } from "@/utils/dataProcessing";
import { buildBackendUrl, resolveBackendHost } from "@/helpers/backendUrl";
import { DEFAULT_CHAT_BOX_SETTINGS, normalizeChatBoxSettings } from "@/config/researchOptions";
import { ChatBoxSettings, Data, ChatData, ChatMessage, QuestionData } from "@/types/data";
import { buildContinueRequest, stageContinueRequest } from "@/helpers/researchSession";
import { getConversationId } from "@/helpers/conversationId";
import ContinueResearchButton from "@/components/research/ContinueResearchButton";
import { toast } from "react-hot-toast";
import { useIsMobile } from "@/hooks/useIsMobile";

import NotFoundContent from "@/components/research/NotFoundContent";
import LoadingDots from "@/components/LoadingDots";
import DesktopShell from "@/components/desktop/DesktopShell";
import DesktopReport from "@/components/desktop/DesktopReport";

// Import mobile components
import MobileShell from "@/components/mobile/MobileShell";
import MobileReport from "@/components/mobile/MobileReport";

const resolveApiUrl = (path: string): string => {
  const resolution = resolveBackendHost();
  if (resolution.error) {
    throw new Error(resolution.error);
  }
  return buildBackendUrl(resolution.host, path);
};

export default function ResearchPage({ params }: { params: { id: string } }) {
  const router = useRouter();
  const { id } = params;
  const [loading, setLoading] = useState(true);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [reportType, setReportType] = useState("");
  const [serverChatMessages, setServerChatMessages] = useState<ChatMessage[]>([]);
  const [storedOnServer, setStoredOnServer] = useState(false);
  const [chatPromptValue, setChatPromptValue] = useState("");
  const [orderedData, setOrderedData] = useState<Data[]>([]);
  const [allLogs, setAllLogs] = useState<any[]>([]);
  const [isStopped, setIsStopped] = useState(false);
  const [currentResearchId, setCurrentResearchId] = useState<string | null>(null);
  const [reportSessionId, setReportSessionId] = useState<string>(id);
  const [isProcessingChat, setIsProcessingChat] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const isMobile = useIsMobile();
  const [chatBoxSettings, setChatBoxSettings] = useState<ChatBoxSettings>(DEFAULT_CHAT_BOX_SETTINGS);
  const settingsLoadedRef = useRef(false);
  const skipNextSettingsSaveRef = useRef(false);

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
  }, []);
  const [notFound, setNotFound] = useState(false);
  const [fetchAttempted, setFetchAttempted] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const toastShownRef = useRef(false);

  const { 
    history,
    getResearchById, 
    addChatMessage,
    getChatMessages,
    updateResearch,
    deleteResearch
  } = useResearchHistoryContext();

  // Toggle sidebar
  const toggleSidebar = () => {
    setSidebarOpen(!sidebarOpen);
  };

  // Handle selecting a research from the sidebar
  const handleSelectResearch = async (researchId: string) => {
    if (researchId !== id) {
      router.push(`/research/${researchId}`);
    }
    setSidebarOpen(false);
  };

  // Save chatBoxSettings to localStorage after the initial load
  useEffect(() => {
    if (!settingsLoadedRef.current) return;
    if (skipNextSettingsSaveRef.current) {
      skipNextSettingsSaveRef.current = false;
      return;
    }
    localStorage.setItem('chatBoxSettings', JSON.stringify(chatBoxSettings));
  }, [chatBoxSettings]);

  // Load research data on mount
  useEffect(() => {
    // Prevent multiple fetch attempts for the same ID
    if (fetchAttempted) {
      console.log(`Skipping duplicate fetch for research ${id} (already attempted)`);
      return;
    }
    
    const fetchResearch = async () => {
      setLoading(true);
      setFetchAttempted(true); // Mark that we've attempted a fetch
      console.log(`Attempting to load research ${id}...`);
      
      // Reset toast tracking on each fetch attempt
      toastShownRef.current = false;
      
      // Step 1: Try to find it in localStorage first
      const storedHistory = localStorage.getItem('researchHistory');
      let localItem = null;
      
      if (storedHistory) {
        try {
          const localHistory = JSON.parse(storedHistory);
          localItem = localHistory.find((item: any) => item.id === id);
          
          if (localItem) {
            console.log(`Found research ${id} in localStorage!`);
            console.log(`- Question length: ${localItem.question.length}`);
            console.log(`- Answer length: ${localItem.answer?.length || 0}`);
          }
        } catch (error) {
          console.error('Error parsing localStorage:', error);
        }
      }
      
      // Step 2: Try to find it in the backend
      let foundInBackend = false;
      try {
        console.log(`Checking backend for research ${id}...`);
        const response = await fetch(resolveApiUrl(`/api/reports/${id}`));
        
        if (response.ok) {
          console.log(`Found research ${id} in backend!`);
          foundInBackend = true;
          const data = await response.json();
          
          // Validate backend data
          if (!data.report) {
            console.error(`Backend response missing report object for ${id}`);
          } else {
            console.log(`- Question length: ${data.report.question.length}`);
            console.log(`- Answer length: ${data.report.answer?.length || 0}`);
            
            // Use the backend data, ensuring orderedData and chatMessages are arrays
            setQuestion(data.report.question);
            setAnswer(data.report.answer || '');
            setReportType(typeof data.report.report_type === 'string' ? data.report.report_type : '');
            setReportSessionId(
              typeof data.report.session_id === 'string' && data.report.session_id.trim()
                ? data.report.session_id
                : id
            );
            setOrderedData(Array.isArray(data.report.orderedData) ? data.report.orderedData : []);
            setStoredOnServer(true);
            setCurrentResearchId(id);
            try {
              const chatResponse = await fetch(resolveApiUrl(`/api/reports/${id}/chat`));
              if (chatResponse.ok) {
                const chatData = await chatResponse.json();
                setServerChatMessages(Array.isArray(chatData.chatMessages) ? chatData.chatMessages : []);
              }
            } catch (chatError) {
              console.warn('Failed to load chat messages:', chatError);
            }
            setLoading(false);
          }
        } else if (response.status === 500) {
          // Handle server error
          console.error(`Backend server error when fetching research ${id}`);
          
          // Only show error toast if we haven't shown a toast yet in this component instance
          if (!toastShownRef.current) {
            console.log('Showing backend error toast');
            toast.error("服务器连接失败；如有本地数据将使用本地数据。", {
              id: `server-error-${id}`, // Unique ID per research
            });
            toastShownRef.current = true;
          }
          
          // If we have local data, use it even if backend fails
          if (localItem) {
            setQuestion(localItem.question);
            setAnswer(localItem.answer || '');
            setReportType(typeof localItem.report_type === 'string' ? localItem.report_type : '');
            setReportSessionId(
              typeof localItem.session_id === 'string' && localItem.session_id.trim()
                ? localItem.session_id
                : id
            );
            setOrderedData(Array.isArray(localItem.orderedData) ? localItem.orderedData : []);
            setServerChatMessages(Array.isArray(localItem.chatMessages) ? localItem.chatMessages : []);
            setStoredOnServer(false);
            setCurrentResearchId(id);
            setLoading(false);
            return;
          }
          
          // If no local data, show not found
          setNotFound(true);
          setLoading(false);
        } else {
          console.log(`Research ${id} not found in backend (status: ${response.status})`);
        }
      } catch (error) {
        console.error('Error fetching from backend:', error);
        
        // Only show error toast if we haven't shown a toast yet in this component instance
        if (!toastShownRef.current) {
          console.log('Showing fetch error toast');
          toast.error("无法连接服务器；如有本地数据将使用本地数据。", {
            id: `fetch-error-${id}`, // Unique ID per research
          });
          toastShownRef.current = true;
        }
        
        // If we have local data, use it as fallback
        if (localItem) {
          setQuestion(localItem.question);
          setAnswer(localItem.answer || '');
          setReportType(typeof localItem.report_type === 'string' ? localItem.report_type : '');
          setReportSessionId(
            typeof localItem.session_id === 'string' && localItem.session_id.trim()
              ? localItem.session_id
              : id
          );
          setOrderedData(Array.isArray(localItem.orderedData) ? localItem.orderedData : []);
          setServerChatMessages(Array.isArray(localItem.chatMessages) ? localItem.chatMessages : []);
          setStoredOnServer(false);
          setCurrentResearchId(id);
          setLoading(false);
          return;
        }
      }
      
      // Step 3: If found in localStorage but not in backend, save it
      if (localItem && !foundInBackend) {
        console.log(`Saving research ${id} from localStorage to backend...`);
        try {
          // Ensure data is clean and serializable
          const cleanItem = {
            id: localItem.id,
            question: localItem.question,
            answer: localItem.answer || '',
            orderedData: Array.isArray(localItem.orderedData) ? JSON.parse(JSON.stringify(localItem.orderedData)) : [],
            chatMessages: Array.isArray(localItem.chatMessages) ? JSON.parse(JSON.stringify(localItem.chatMessages)) : [],
            ...(localItem.report_type ? { report_type: localItem.report_type } : {}),
            ...(localItem.session_id ? { session_id: localItem.session_id } : {}),
            ...(localItem.parent_research_id ? { parent_research_id: localItem.parent_research_id } : {}),
          };
          
          const saveResponse = await fetch(resolveApiUrl('/api/reports'), {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
            },
            body: JSON.stringify(cleanItem),
          });
          
          if (saveResponse.ok) {
            console.log(`Successfully saved research ${id} to backend!`);
          } else {
            console.warn(`Failed to save research to backend: ${await saveResponse.text()}`);
          }
          
          // Use the localStorage data
          setQuestion(localItem.question);
          setAnswer(localItem.answer || '');
          setReportType(typeof localItem.report_type === 'string' ? localItem.report_type : '');
          setReportSessionId(
            typeof localItem.session_id === 'string' && localItem.session_id.trim()
              ? localItem.session_id
              : id
          );
          setOrderedData(Array.isArray(localItem.orderedData) ? localItem.orderedData : []);
          setServerChatMessages(Array.isArray(localItem.chatMessages) ? localItem.chatMessages : []);
          setStoredOnServer(saveResponse.ok);
          setCurrentResearchId(id);
          setLoading(false);
        } catch (error) {
          console.error('Error saving to backend:', error);
          
          // Still use the localStorage data even if save fails
          setQuestion(localItem.question);
          setAnswer(localItem.answer || '');
          setReportType(typeof localItem.report_type === 'string' ? localItem.report_type : '');
          setReportSessionId(
            typeof localItem.session_id === 'string' && localItem.session_id.trim()
              ? localItem.session_id
              : id
          );
          setOrderedData(Array.isArray(localItem.orderedData) ? localItem.orderedData : []);
          setServerChatMessages(Array.isArray(localItem.chatMessages) ? localItem.chatMessages : []);
          setStoredOnServer(false);
          setCurrentResearchId(id);
          setLoading(false);
        }
      }
      
      // Step 4: If not found anywhere, show not found message
      if (!localItem && !foundInBackend) {
        console.log(`Research ${id} not found anywhere`);
        setNotFound(true);
        setLoading(false);
      }
    };
    
    fetchResearch();
  }, [id, fetchAttempted]);

  // Process ordered data into logs for display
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

  // Scroll to bottom when chat updates
  const scrollToBottom = () => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    // Scroll to bottom when orderedData changes
    if (isProcessingChat === false && orderedData.length > 0) {
      setTimeout(scrollToBottom, 100); // Small delay to ensure content is rendered
    }
  }, [orderedData, isProcessingChat]);

  const handleChat = async (message: string) => {
    if (isProcessingChat || !currentResearchId || !answer) return;
    
    setIsProcessingChat(true);
    setChatPromptValue("");
    
    // Create a user message
    const userMessage: ChatMessage = {
      role: 'user',
      content: message,
      timestamp: Date.now()
    };
    
    // Create question data object to be shown immediately
    const questionData: QuestionData = { type: 'question', content: message };
    
    // IMPORTANT CHANGE: Add user question to UI immediately for better responsiveness
    setOrderedData(prevOrder => [...prevOrder, questionData]);
    
    // Then add to history asynchronously
    try {
      await addChatMessage(currentResearchId, userMessage);
    } catch (error) {
      console.error('Error adding chat message to history:', error);
    }
    setServerChatMessages(prev => [...prev, userMessage]);
    
    try {
      // Get all chat messages for this research
      const chatMessages = serverChatMessages.length > 0 ? serverChatMessages : getChatMessages(currentResearchId);
      
      // Format messages to ensure they only contain role and content properties
      const formattedMessages = [...chatMessages, userMessage].map(msg => ({
        role: msg.role,
        content: msg.content
      }));
      
      // Call the chat API
      const conversationId = getConversationId(currentResearchId);
      const response = await fetch(resolveApiUrl('/api/chat'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          report: answer,
          messages: formattedMessages,
          research_id: currentResearchId,
          ...(conversationId ? { conversation_id: conversationId } : {}),
        }),
      });
      
      const data = await response.json().catch(() => ({}));
      if (!response.ok || data.error) {
        throw new Error(data.error || `追问请求失败：${response.status}`);
      }
      
      if (data.response) {
        // Add AI response to chat history asynchronously
        try {
          await addChatMessage(currentResearchId, data.response);
        } catch (error) {
          console.error('Error adding AI response to history:', error);
        }
        setServerChatMessages(prev => [...prev, data.response]);
        
        // Add response to the UI with any metadata
        const chatData: ChatData = { 
          type: 'chat', 
          content: data.response.content,
          metadata: data.response.metadata // Include metadata from the response
        };
        setOrderedData(prevOrder => [...prevOrder, chatData]);
        
        // Update research in history with both question and response asynchronously
        // Create a copy of the current orderedData plus the new items
        const updatedOrderedData = [...orderedData, questionData, chatData];
        updateResearch(currentResearchId, answer, updatedOrderedData).catch(error => {
          console.error('Error updating research:', error);
        });
      } else {
        // Show error message
        const errorChatData: ChatData = { 
          type: 'chat', 
          content: '抱歉，出了点问题，请重试。'
        };
        setOrderedData(prevOrder => [...prevOrder, errorChatData]);
      }
    } catch (error) {
      console.error('Error during chat:', error);
      toast.error('追问失败，请稍后重试。');
      
      // Add error message
      const errorChatData: ChatData = { 
        type: 'chat', 
        content: '抱歉，处理你的请求时出错，请重试。'
      };
      setServerChatMessages(prev => [...prev, {
        role: 'assistant',
        content: '追问失败，请检查服务配置后重试。报告内容未受影响。',
        timestamp: Date.now(),
      }]);
      setOrderedData(prevOrder => [...prevOrder, errorChatData]);
    } finally {
      setIsProcessingChat(false);
    }
  };

  const handleNewResearch = () => {
    router.push('/');
  };

  const handleContinueResearch = (question: string) => {
    if (!currentResearchId) return;
    const request = buildContinueRequest(
      { id: currentResearchId, session_id: reportSessionId || currentResearchId },
      question
    );
    if (!request) {
      toast.error('请输入要继续研究的问题');
      return;
    }
    if (!stageContinueRequest(request)) {
      toast.error('无法暂存继续研究请求，请稍后重试');
      return;
    }
    router.push('/');
  };

  const handleCopyUrl = () => {
    const url = window.location.href;
    navigator.clipboard.writeText(url)
      .then(() => {
        toast.success("URL 已复制到剪贴板！", {
          id: `copy-success-${id}`, // Unique ID per research
        });
      })
      .catch(() => {
        toast.error("复制 URL 失败", {
          id: `copy-error-${id}`, // Unique ID per research
        });
      });
  };

  // Custom toast options for this page
  const toastOptions = {
    duration: 4000,
    id: 'research-page-toast',
    style: {
      background: '#363636',
      color: '#fff',
    }
  };

  // Render mobile content
  const renderMobileContent = () => {
    if (notFound) {
      return <NotFoundContent onNewResearch={handleNewResearch} />;
    }
    
    if (loading) {
      return (
        <div className="min-h-[100dvh] flex items-center justify-center">
          <LoadingDots />
        </div>
      );
    }
    
    // Make sure we're loading chat messages for the current research
    const chatMessages = currentResearchId ? getChatMessages(currentResearchId) : [];
    
    return (
      <MobileReport
        question={question}
        answer={answer}
        orderedData={orderedData}
        allLogs={allLogs}
        chatMessages={chatMessages}
        loading={false}
        isProcessingChat={isProcessingChat}
        handleChat={handleChat}
      />
    );
  };

  // Mobile layout
  if (isMobile) {
    return (
      <MobileShell
        history={history}
        active="report"
        breadcrumb="报告阅读"
        title={question || "研究报告"}
        onNewResearch={handleNewResearch}
        onGoHome={() => router.push("/")}
        onSelectResearch={handleSelectResearch}
        onDeleteResearch={deleteResearch}
        chatBoxSettings={chatBoxSettings}
        setChatBoxSettings={setChatBoxSettings}
        actions={
          <>
            {currentResearchId && !loading && (
              <ContinueResearchButton onContinue={handleContinueResearch} buttonClassName="wm-chip" />
            )}
            <button className="wm-chip" type="button" onClick={handleCopyUrl}>
              分享
            </button>
          </>
        }
        scroll={false}
      >
        {renderMobileContent()}
      </MobileShell>
    );
  }

  const shellCommon = {
    history,
    active: "report" as const,
    breadcrumb: "报告阅读",
    onNewResearch: handleNewResearch,
    onGoHome: () => router.push("/"),
    onSelectResearch: handleSelectResearch,
    onOpenHistory: () => router.push("/"),
    chatBoxSettings,
    setChatBoxSettings,
  };

  const desktopActions = currentResearchId ? (
    <>
      {!loading && (
        <ContinueResearchButton onContinue={handleContinueResearch} buttonClassName="wd-pill" />
      )}
      {storedOnServer ? (
        <button className="wd-pill" type="button" onClick={handleCopyUrl}>
          分享
        </button>
      ) : (
        <span className="wd-pill" aria-disabled="true" title="服务器保存失败，报告仅保存在本机">
          仅保存在本机
        </span>
      )}
    </>
  ) : null;

  if (loading) {
    return (
      <DesktopShell {...shellCommon} variant="report" actions={desktopActions}>
        <div className="wd-loading-block">正在读取报告…</div>
      </DesktopShell>
    );
  }

  if (notFound) {
    return (
      <DesktopShell {...shellCommon} variant="report">
        <div className="wd-empty">
          找不到这份报告。它可能已被删除，或仍只保存在另一台设备的本地研究记录中。
        </div>
      </DesktopShell>
    );
  }

  const chatMessages = serverChatMessages.length > 0
    ? serverChatMessages
    : currentResearchId
      ? getChatMessages(currentResearchId)
      : [];

  return (
    <DesktopShell {...shellCommon} variant="report" actions={desktopActions}>
      <DesktopReport
        question={question}
        answer={answer}
        orderedData={orderedData}
        allLogs={allLogs}
        chatMessages={chatMessages}
        chatBoxSettings={chatBoxSettings}
        loading={false}
        status="ready"
        reportType={reportType}
        isProcessingChat={isProcessingChat}
        onBack={handleNewResearch}
        handleChat={handleChat}
      />
    </DesktopShell>
  );
} 