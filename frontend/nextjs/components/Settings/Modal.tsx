import React, { useState, useEffect, useRef, useCallback } from "react";
import './Settings.css';
import ChatBox from './ChatBox';
import { ChatBoxSettings } from '@/types/data';
import { createPortal } from 'react-dom';
import { motion, AnimatePresence } from "framer-motion";
import { normalizeBackendUrl } from '@/helpers/backendUrl';
import './settings-modal-white.css';

interface ChatBoxProps {
  chatBoxSettings: ChatBoxSettings;
  setChatBoxSettings: React.Dispatch<React.SetStateAction<ChatBoxSettings>>;
  controlledOpen?: boolean;
  onOpenChange?: (open: boolean) => void;
  hideTrigger?: boolean;
}

interface Domain {
  value: string;
}

const Modal: React.FC<ChatBoxProps> = ({
  chatBoxSettings,
  setChatBoxSettings,
  controlledOpen,
  onOpenChange,
  hideTrigger = false,
}) => {
  const [internalOpen, setInternalOpen] = useState(false);
  const [activeTab, setActiveTab] = useState('report_settings');
  const [mounted, setMounted] = useState(false);
  const triggerRef = useRef<HTMLElement | null>(null);
  const wasOpenRef = useRef(false);
  const showModal = controlledOpen ?? internalOpen;
  const setShowModal = useCallback((next: boolean) => {
    if (controlledOpen === undefined) {
      setInternalOpen(next);
    }
    onOpenChange?.(next);
  }, [controlledOpen, onOpenChange]);

  useEffect(() => {
    if (showModal && !wasOpenRef.current) {
      triggerRef.current = document.activeElement as HTMLElement | null;
      wasOpenRef.current = true;
      const timer = window.setTimeout(() => {
        document.querySelector<HTMLButtonElement>('.settings-modal-close')?.focus();
      }, 50);
      const handleKeyDown = (event: KeyboardEvent) => {
        if (event.key === 'Escape') {
          setShowModal(false);
        }
      };
      document.addEventListener('keydown', handleKeyDown);
      return () => {
        window.clearTimeout(timer);
        document.removeEventListener('keydown', handleKeyDown);
      };
    }

    if (!showModal && wasOpenRef.current) {
      wasOpenRef.current = false;
      triggerRef.current?.focus();
      triggerRef.current = null;
    }
  }, [showModal, setShowModal]);
  
  const [apiVariables, setApiVariables] = useState<Record<string, string>>({
    DOC_PATH: './my-docs',
  });
  const [backendUrlOverride, setBackendUrlOverride] = useState('');
  const [settingsError, setSettingsError] = useState('');

  // Mount the component
  useEffect(() => {
    setMounted(true);
    return () => setMounted(false);
  }, []);

  useEffect(() => {
    const storedConfig = localStorage.getItem('apiVariables');
    if (storedConfig) {
      try {
        setApiVariables(JSON.parse(storedConfig));
      } catch {
        setSettingsError('本地服务配置无法解析，已忽略受损配置；历史记录与文档未受影响。');
      }
    }
    setBackendUrlOverride(localStorage.getItem('GPTR_API_URL') || '');

    // Handle body scroll when modal is shown/hidden
    if (showModal) {
      document.body.style.overflow = 'hidden';
      const header = document.querySelector('.settings .App-header');
      if (header) {
        header.classList.remove('App-header');
      }
    } else {
      document.body.style.overflow = '';
    }
    
    // Cleanup function
    return () => {
      document.body.style.overflow = '';
    };
  }, [showModal]);

  const handleSaveChanges = () => {
    const trimmedBackendUrl = backendUrlOverride.trim();
    if (trimmedBackendUrl) {
      const normalized = normalizeBackendUrl(trimmedBackendUrl);
      if ('error' in normalized) {
        setSettingsError(normalized.error);
        return;
      }
      localStorage.setItem('GPTR_API_URL', normalized.url);
    } else {
      localStorage.removeItem('GPTR_API_URL');
    }

    setChatBoxSettings({
      ...chatBoxSettings
    });
    // Save both apiVariables AND chatBoxSettings to localStorage
    localStorage.setItem('apiVariables', JSON.stringify(apiVariables));
    localStorage.setItem('chatBoxSettings', JSON.stringify(chatBoxSettings));
    setSettingsError('');
    setShowModal(false);
  };

  const handleInputChange = (e: { target: { name: any; value: any; }; }) => {
    const { name, value } = e.target;
    setApiVariables(prevState => ({
      ...prevState,
      [name]: value
    }));
    localStorage.setItem('apiVariables', JSON.stringify({
      ...apiVariables,
      [name]: value
    }));
  };

  // Animation variants
  const fadeIn = {
    hidden: { opacity: 0 },
    visible: { opacity: 1, transition: { duration: 0.3 } }
  };

  const slideUp = {
    hidden: { opacity: 0, y: 20 },
    visible: { opacity: 1, y: 0, transition: { duration: 0.3, ease: "easeOut" } }
  };

  // Create modal content
  const modalContent = showModal && (
    <AnimatePresence>
      <motion.div 
        key="modal-overlay"
        className="fixed inset-0 z-[1000] flex items-center justify-center overflow-auto" 
        initial="hidden"
        animate="visible"
        exit="hidden"
        variants={fadeIn}
        style={{ backdropFilter: 'blur(5px)' }}
        onClick={(e) => {
          // Close when clicking the backdrop, not the modal content
          if (e.target === e.currentTarget) setShowModal(false);
        }}
      >
        <motion.div 
          className="relative w-auto max-w-3xl z-[1001] mx-6 my-8 md:mx-auto max-w-[calc(100vw-24px)]"
          variants={slideUp}
        >
          <div className="relative">
            {/* Subtle border with hint of glow */}
            <div className="absolute -inset-0.5 bg-gradient-to-r from-white/10 via-white/5 to-white/10 rounded-xl blur-sm opacity-50 shadow-sm"></div>
            
            {/* Modal content */}
            <div className="relative flex flex-col rounded-lg overflow-hidden bg-white border border-[#E5E5E5] text-[#454545] shadow-xl transition-shadow duration-300">
              {/* Header with subtler accent */}
              <div className="bg-white p-5 border-b border-[#E5E5E5]">
                <div className="flex items-center justify-between">
                  <h3 className="text-xl font-semibold text-white">
                    <span className="mr-2">⚙️</span>
                    <span className="text-[#3A3A3A]">Preferences</span>
                  </h3>
                  <button
                    className="settings-modal-close p-1 ml-auto text-[#8A8A8A] hover:text-[#3A3A3A] transition-colors duration-200"
                    onClick={() => setShowModal(false)}
                  >
                    <svg className="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12"></path>
                    </svg>
                  </button>
                </div>
              </div>
              
              {/* Body with content */}
              <div className="relative p-6 flex-auto bg-white modal-content settings-modal-body">
                {false && (<div className="tabs mb-4">
                  <button onClick={() => setActiveTab('report_settings')} className={`tab-button ${activeTab === 'report_settings' ? 'active' : ''}`}>Report Settings</button>
                </div>)}

                <div className="mb-5 rounded-lg border border-[#E5E5E5] bg-[#FAFAFA] p-4">
                  <h4 className="text-sm font-medium text-[#3A3A3A]">服务连接</h4>
                  <label className="mt-3 block text-xs text-[#6F6F6F]" htmlFor="backend-url-override">
                    浏览器后端地址（可选）
                  </label>
                  <input
                    id="backend-url-override"
                    className="mt-1 w-full rounded-md border border-[#E2E2E2] bg-white px-3 py-2 text-sm text-[#454545] outline-none focus:border-[#BDBDBD]"
                    value={backendUrlOverride}
                    onChange={(event) => setBackendUrlOverride(event.target.value)}
                    placeholder="留空时使用构建时的 NEXT_PUBLIC_GPTR_API_URL"
                  />
                  <p className="mt-2 text-xs leading-relaxed text-[#6F6F6F]">
                    保存后对新的 HTTP/WS/下载请求生效；刷新页面可重新加载历史。地址必须是 http:// 或 https:// 服务地址。
                  </p>

                  <label className="mt-3 block text-xs text-[#6F6F6F]" htmlFor="langgraph-host-url">
                    LangGraph 服务地址（可选）
                  </label>
                  <input
                    id="langgraph-host-url"
                    name="LANGGRAPH_HOST_URL"
                    className="mt-1 w-full rounded-md border border-[#E2E2E2] bg-white px-3 py-2 text-sm text-[#454545] outline-none focus:border-[#BDBDBD]"
                    value={typeof apiVariables.LANGGRAPH_HOST_URL === 'string' ? apiVariables.LANGGRAPH_HOST_URL : ''}
                    onChange={handleInputChange}
                    placeholder="仅多智能体且使用独立 LangGraph 服务时填写"
                  />
                  <p className="mt-2 text-xs leading-relaxed text-[#6F6F6F]">
                    LangGraph 是独立服务地址，不会被普通 FastAPI 地址覆盖。密钥不在此处显示或保存。
                  </p>

                  {settingsError && <p className="mt-3 text-xs text-[#8C3B3B]">{settingsError}</p>}
                </div>

                {activeTab === 'report_settings' && (
                  <div className="App">
                    <header className="App-header">
                      <ChatBox setChatBoxSettings={setChatBoxSettings} chatBoxSettings={chatBoxSettings} />
                    </header>
                  </div>
                )}
              </div>
              
              {/* Footer with actions */}
              <div className="flex items-center justify-end p-4 border-t border-[#E5E5E5] bg-white">
                <button
                  className="mr-3 px-4 py-2 text-sm font-medium bg-[#F2F2F2] text-[#5B5B5B] hover:bg-[#E8E8E8] rounded-md transition-colors duration-200"
                  onClick={() => setShowModal(false)}
                >
                  Cancel
                </button>
                <button
                  className="px-6 py-2.5 text-sm font-medium rounded-md text-white bg-[#4A4A4A] text-white hover:bg-[#3E3E3E] shadow-sm transition-all duration-300 focus:outline-none focus:ring-1 focus:ring-[#9A9A9A] focus:ring-offset-1 focus:ring-offset-white"
                  onClick={handleSaveChanges}
                >
                  Save Changes
                </button>
              </div>
            </div>
          </div>
        </motion.div>
      </motion.div>
      <motion.div 
        key="modal-background"
        className="fixed inset-0 z-[999] bg-black"
        initial={{ opacity: 0 }}
        animate={{ opacity: 0.6 }}
        exit={{ opacity: 0 }}
      ></motion.div>
    </AnimatePresence>
  );

  return (
    <div className="settings">
      {!hideTrigger && (
        <button
          className="bg-gray-900 text-white px-6 py-3 rounded-lg shadow-sm hover:shadow-teal-400/10 transition-all duration-300 border border-gray-800 hover:border-teal-500/30"
          type="button"
          onClick={() => setShowModal(true)}
        >
          <span className="flex items-center">
            <svg xmlns="http://www.w3.org/2000/svg" className="h-5 w-5 mr-2" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z" />
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
            </svg>
            Preferences
          </span>
        </button>
      )}
      {mounted && showModal && createPortal(modalContent, document.body)}
    </div>
  );
};

export default Modal;