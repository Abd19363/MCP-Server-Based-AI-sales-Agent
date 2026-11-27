// ChatInput.jsx – text input area for the AI Assistant
"use client";

import { useState, useRef } from "react";

export default function ChatInput({ onSend, loading }) {
  const [text, setText] = useState("");
  const textareaRef = useRef(null);

  const handleKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  };

  const submit = () => {
    const trimmed = text.trim();
    if (!trimmed) return;
    onSend(trimmed);
    setText("");
    // focus back for convenience
    textareaRef.current?.focus();
  };

  return (
    <div className="p-4 border-t border-[#3c4a42] flex items-end gap-2 bg-[#051424]">
      <textarea
        ref={textareaRef}
        rows={1}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={handleKeyDown}
        placeholder="Type your message..."
        className="flex-1 resize-none bg-[#0d1c2d] border border-[#3c4a42] rounded-lg p-2 text-sm text-[#d4e4fa] placeholder-[#86948a] focus:outline-none focus:border-[#10b981] focus:ring-2 focus:ring-[#10b981]/20 disabled:opacity-50"
        disabled={loading}
      />
      <button
        onClick={submit}
        disabled={loading || text.trim() === ""}
        className="px-4 py-2 bg-[#10b981] hover:bg-[#059669] text-white rounded disabled:opacity-50 disabled:cursor-not-allowed"
      >
        Send
      </button>
    </div>
  );
}

