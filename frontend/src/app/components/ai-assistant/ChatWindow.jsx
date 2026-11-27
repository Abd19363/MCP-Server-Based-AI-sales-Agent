"use client";

import { useState, useEffect, useRef } from "react";
import { useRouter } from "next/navigation";
import {
  MessageSquare,
  Plus,
  Trash2,
  Bot,
  Menu,
  X,
  Sparkles,
  Clock,
  ArrowLeft,
  LayoutDashboard,
} from "lucide-react";
import ChatMessage from "./ChatMessage";
import ChatInput from "./ChatInput";
import SuggestedQuestions from "./SuggestedQuestions";
import api from "@/Services/api";

const STORAGE_KEY = "erp_ai_conversations";
const ACTIVE_KEY = "erp_ai_active_id";

function createNewConversation(title = "New Conversation") {
  return {
    id: `conv_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
    title,
    messages: [],
    createdAt: new Date().toISOString(),
    updatedAt: new Date().toISOString(),
  };
}

export default function ChatWindow() {
  const router = useRouter();
  const [conversations, setConversations] = useState([]);
  const [activeId, setActiveId] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [isClient, setIsClient] = useState(false);

  const messagesEndRef = useRef(null);

  // Initialize from localStorage on mount (client-side only)
  useEffect(() => {
    setIsClient(true);
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      const parsed = raw ? JSON.parse(raw) : null;
      if (Array.isArray(parsed) && parsed.length > 0) {
        const savedActiveId = localStorage.getItem(ACTIVE_KEY);
        const exists = parsed.some((c) => c.id === savedActiveId);
        const active = exists ? savedActiveId : parsed[0].id;
        setConversations(parsed);
        setActiveId(active);
        return;
      }
    } catch (err) {
      console.error("Error reading saved conversations:", err);
    }

    const fresh = createNewConversation();
    setConversations([fresh]);
    setActiveId(fresh.id);
  }, []);

  // Helper to persist conversations & active ID
  const persist = (nextConversations, nextActiveId) => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(nextConversations));
      if (nextActiveId) {
        localStorage.setItem(ACTIVE_KEY, nextActiveId);
      }
    } catch (err) {
      console.error("Error saving conversations:", err);
    }
  };

  const activeConv = conversations.find((c) => c.id === activeId) || conversations[0];

  // Auto-scroll to bottom on new messages
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [activeConv?.messages, loading]);

  const handleSend = async (text) => {
    if (!text || !activeId) return;

    const userMsg = {
      role: "user",
      content: text,
      timestamp: new Date().toISOString(),
    };

    // Update conversation with user message and title
    const updatedConversations = conversations.map((conv) => {
      if (conv.id === activeId) {
        const isDefault = conv.title === "New Conversation" || !conv.title;
        const newTitle = isDefault
          ? text.length > 32
            ? text.slice(0, 32) + "..."
            : text
          : conv.title;
        return {
          ...conv,
          title: newTitle,
          messages: [...conv.messages, userMsg],
          updatedAt: new Date().toISOString(),
        };
      }
      return conv;
    });

    setConversations(updatedConversations);
    persist(updatedConversations, activeId);

    setLoading(true);
    setError("");

    try {
      const response = await api.post("/api/chat", { message: text });
      const aiMsg = {
        role: "assistant",
        content: response?.content || "No response received.",
        timestamp: new Date().toISOString(),
      };

      setConversations((prev) => {
        const next = prev.map((conv) => {
          if (conv.id === activeId) {
            return {
              ...conv,
              messages: [...conv.messages, aiMsg],
              updatedAt: new Date().toISOString(),
            };
          }
          return conv;
        });
        persist(next, activeId);
        return next;
      });
    } catch (err) {
      console.error("Chat error:", err);
      setError(
        err?.message ||
        err?.response?.data?.detail ||
        "Failed to fetch response. Please verify that the backend server is running."
      );
    } finally {
      setLoading(false);
    }
  };

  // Start a new conversation while keeping all previous chats saved
  const startNewConversation = () => {
    // If the current chat is already empty, just keep it active
    if (activeConv && activeConv.messages.length === 0) {
      setError("");
      return;
    }

    const newConv = createNewConversation();
    const updated = [newConv, ...conversations];
    setConversations(updated);
    setActiveId(newConv.id);
    persist(updated, newConv.id);
    setError("");
  };

  // Switch to another conversation
  const selectConversation = (id) => {
    setActiveId(id);
    persist(conversations, id);
    setError("");
  };

  // Delete a specific conversation
  const deleteConversation = (e, idToDelete) => {
    e.stopPropagation();
    const filtered = conversations.filter((c) => c.id !== idToDelete);
    if (filtered.length === 0) {
      const fresh = createNewConversation();
      setConversations([fresh]);
      setActiveId(fresh.id);
      persist([fresh], fresh.id);
    } else {
      setConversations(filtered);
      if (activeId === idToDelete) {
        setActiveId(filtered[0].id);
        persist(filtered, filtered[0].id);
      } else {
        persist(filtered, activeId);
      }
    }
  };

  const formatTime = (isoString) => {
    if (!isoString) return "";
    try {
      const d = new Date(isoString);
      return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    } catch {
      return "";
    }
  };

  if (!isClient) {
    return (
      <div className="flex items-center justify-center h-[75vh] text-[#86948a]">
        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-[#10b981] mr-3"></div>
        Loading AI Assistant...
      </div>
    );
  }

  return (
    <div className="flex h-[82vh] w-full max-w-6xl mx-auto rounded-2xl bg-[#091524] border border-[#1e3146] overflow-hidden shadow-2xl">
      {/* Sidebar - Past Conversations */}
      <div
        className={`
          ${sidebarOpen ? "w-72 sm:w-80 flex" : "hidden"}
          flex-col bg-[#060f1b] border-r border-[#1e3146] transition-all duration-200
        `}
      >
        {/* Sidebar Header */}
        <div className="p-4 border-b border-[#1e3146] flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Sparkles className="w-5 h-5 text-[#10b981]" />
            <span className="font-semibold text-sm text-[#d4e4fa]">Chat History</span>
            <span className="text-xs px-2 py-0.5 rounded-full bg-[#1e3146] text-[#86948a]">
              {conversations.length}
            </span>
          </div>
          <button
            onClick={startNewConversation}
            className="flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium bg-[#10b981] hover:bg-[#059669] text-white rounded-lg transition shadow cursor-pointer"
            title="Start a new chat"
          >
            <Plus className="w-3.5 h-3.5" />
            New
          </button>
        </div>

        {/* Conversation List */}
        <div className="flex-1 overflow-y-auto p-2 space-y-1">
          {conversations.map((conv) => {
            const isActive = conv.id === activeId;
            return (
              <div
                key={conv.id}
                onClick={() => selectConversation(conv.id)}
                className={`
                  group relative flex items-center justify-between p-3 rounded-xl cursor-pointer text-sm transition
                  ${
                    isActive
                      ? "bg-[#10b981]/15 text-[#4edea3] border border-[#10b981]/30 font-medium"
                      : "text-[#86948a] hover:bg-[#101f33] hover:text-[#d4e4fa]"
                  }
                `}
              >
                <div className="flex items-start gap-2.5 overflow-hidden flex-1 mr-2">
                  <MessageSquare
                    className={`w-4 h-4 mt-0.5 shrink-0 ${
                      isActive ? "text-[#4edea3]" : "text-[#5b6e82]"
                    }`}
                  />
                  <div className="overflow-hidden">
                    <p className="truncate text-xs sm:text-sm">{conv.title || "Untitled Chat"}</p>
                    <span className="text-[10px] text-[#5b6e82] flex items-center gap-1 mt-0.5">
                      <Clock className="w-2.5 h-2.5" />
                      {formatTime(conv.updatedAt)} • {conv.messages.length} msgs
                    </span>
                  </div>
                </div>

                {/* Delete conversation button */}
                <button
                  onClick={(e) => deleteConversation(e, conv.id)}
                  className="opacity-0 group-hover:opacity-100 p-1.5 hover:text-red-400 rounded-md hover:bg-red-500/10 transition cursor-pointer"
                  title="Delete chat"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            );
          })}
        </div>

        {/* Sidebar Footer: Back to Dashboard Link */}
        <div className="p-3 border-t border-[#1e3146]">
          <button
            onClick={() => router.push("/Home")}
            className="w-full flex items-center gap-2.5 px-3 py-2 text-xs font-medium rounded-xl text-[#86948a] hover:text-[#4edea3] hover:bg-[#101f33] border border-transparent hover:border-[#1e3146] transition cursor-pointer"
          >
            <LayoutDashboard className="w-4 h-4 text-[#10b981]" />
            Back to Dashboard
          </button>
        </div>
      </div>

      {/* Main Chat Area */}
      <div className="flex-1 flex flex-col min-w-0 bg-[#091524]">
        {/* Chat Header */}
        <div className="flex items-center justify-between p-4 border-b border-[#1e3146] bg-[#07111e]">
          <div className="flex items-center gap-3 min-w-0">
            <button
              onClick={() => setSidebarOpen((prev) => !prev)}
              className="p-1.5 rounded-lg bg-[#101f33] text-[#86948a] hover:text-[#d4e4fa] hover:bg-[#152a45] transition cursor-pointer"
              title={sidebarOpen ? "Hide chat history" : "Show chat history"}
            >
              {sidebarOpen ? <X className="w-4 h-4" /> : <Menu className="w-4 h-4" />}
            </button>
            <div className="flex items-center gap-2 min-w-0">
              <div className="w-8 h-8 rounded-lg bg-[#10b981]/20 flex items-center justify-center shrink-0">
                <Bot className="w-5 h-5 text-[#4edea3]" />
              </div>
              <div className="min-w-0">
                <h2 className="text-sm font-semibold text-[#4edea3] truncate">ERP AI Assistant</h2>
                <p className="text-xs text-[#86948a] truncate">
                  {activeConv?.title || "New Conversation"}
                </p>
              </div>
            </div>
          </div>

          {/* Header Action Buttons */}
          <div className="flex items-center gap-2">
            {/* Back to Dashboard Button */}
            <button
              onClick={() => router.push("/Home")}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#101f33] hover:bg-[#152a45] text-[#bbcabf] hover:text-[#4edea3] border border-[#1e3146] text-xs sm:text-sm font-medium transition cursor-pointer shadow-sm"
              title="Return to Dashboard"
            >
              <ArrowLeft className="w-4 h-4 text-[#10b981]" />
              <span className="hidden sm:inline">Back to Dashboard</span>
              <span className="sm:hidden">Dashboard</span>
            </button>

            {/* New Conversation Button */}
            <button
              onClick={startNewConversation}
              className="flex items-center gap-1.5 px-3 py-1.5 bg-[#10b981]/15 text-[#4edea3] border border-[#10b981]/30 rounded-lg hover:bg-[#10b981]/25 text-xs sm:text-sm font-medium transition cursor-pointer shadow-sm"
              title="Start a new conversation"
            >
              <Plus className="w-4 h-4" />
              <span className="hidden sm:inline">New Conversation</span>
              <span className="sm:hidden">New</span>
            </button>
          </div>
        </div>

        {/* Messages List Area */}
        <div className="flex-1 overflow-y-auto p-4 sm:p-6 space-y-4">
          {(!activeConv?.messages || activeConv.messages.length === 0) && !loading && (
            <div className="h-full flex flex-col items-center justify-center text-center max-w-lg mx-auto py-8">
              <div className="w-14 h-14 rounded-2xl bg-[#10b981]/15 flex items-center justify-center mb-4 text-3xl">
                🤖
              </div>
              <h3 className="text-lg sm:text-xl font-bold mb-2 text-[#d4e4fa]">
                Welcome to ERP AI Assistant
              </h3>
              <p className="text-xs sm:text-sm text-[#86948a] mb-6">
                Ask questions about your inventory, products, customers, and invoices using natural language.
              </p>
              <div className="w-full">
                <SuggestedQuestions onSelect={handleSend} />
              </div>
            </div>
          )}

          {activeConv?.messages?.map((msg, idx) => (
            <ChatMessage key={idx} role={msg.role} content={msg.content} />
          ))}

          {loading && (
            <div className="flex items-center gap-2 p-3 rounded-lg bg-[#1c2b3c] max-w-[200px] text-xs text-[#86948a]">
              <span className="animate-spin rounded-full h-3.5 w-3.5 border-b-2 border-[#4edea3]"></span>
              <span>AI is thinking...</span>
            </div>
          )}

          {error && (
            <div className="p-3 bg-red-950/40 border border-red-800/50 text-red-300 rounded-xl text-xs sm:text-sm flex items-start justify-between">
              <span>{error}</span>
              <button
                onClick={() => setError("")}
                className="text-red-400 hover:text-red-200 ml-2"
              >
                ✕
              </button>
            </div>
          )}

          <div ref={messagesEndRef} />
        </div>

        {/* Input */}
        <ChatInput onSend={handleSend} loading={loading} />
      </div>
    </div>
  );
}
