"use client";

import { useRouter } from "next/navigation";
import { ArrowLeft, LayoutDashboard, Sparkles } from "lucide-react";
import ChatWindow from "../components/ai-assistant/ChatWindow.jsx";

export default function AIAssistantPage() {
  const router = useRouter();

  return (
    <div className="min-h-screen bg-[#051424] text-[#d4e4fa] p-3 sm:p-6 md:p-8 flex flex-col">
      {/* Top Header Navigation Bar */}
      <div className="max-w-6xl w-full mx-auto mb-4 flex items-center justify-between">
        <button
          onClick={() => router.push("/Home")}
          className="flex items-center gap-2 px-3.5 py-2 rounded-xl bg-[#091524] hover:bg-[#101f33] border border-[#1e3146] text-xs sm:text-sm text-[#86948a] hover:text-[#4edea3] transition shadow cursor-pointer group"
        >
          <ArrowLeft className="w-4 h-4 text-[#10b981] group-hover:-translate-x-0.5 transition-transform" />
          <span>Back to Dashboard</span>
        </button>

        <div className="flex items-center gap-2 text-xs text-[#5b6e82]">
          <span
            onClick={() => router.push("/Home")}
            className="hover:text-[#4edea3] cursor-pointer transition flex items-center gap-1"
          >
            <LayoutDashboard className="w-3.5 h-3.5" />
            Dashboard
          </span>
          <span>/</span>
          <span className="text-[#4edea3] font-medium flex items-center gap-1">
            <Sparkles className="w-3.5 h-3.5" />
            AI Assistant
          </span>
        </div>
      </div>

      {/* Main Chat Container */}
      <div className="flex-1 max-w-6xl w-full mx-auto">
        <ChatWindow />
      </div>
    </div>
  );
}
