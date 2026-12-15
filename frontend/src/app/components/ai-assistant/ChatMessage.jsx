// ChatMessage.jsx – renders a single chat bubble with safe Markdown & styled lists/tables
"use client";

import React from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

/**
 * Props:
 *   - role: "user" | "assistant"
 *   - content: string (Markdown supported)
 */
export default function ChatMessage({ role, content }) {
  const isUser = role === "user";
  return (
    <div className={`flex ${isUser ? "justify-end" : "justify-start"} my-2.5`}>
      <div
        className={`
          max-w-[92%] sm:max-w-[85%] px-4 py-3 rounded-2xl text-sm leading-relaxed shadow-sm
          ${
            isUser
              ? "bg-[#10b981]/15 text-[#4edea3] border border-[#10b981]/30 rounded-br-xs"
              : "bg-[#132235] text-[#d4e4fa] border border-[#22354a] rounded-bl-xs"
          }
        `}
      >
        <ReactMarkdown
          remarkPlugins={[remarkGfm]}
          components={{
            p({ children }) {
              return <p className="mb-2.5 last:mb-0 leading-relaxed">{children}</p>;
            },
            ul({ children }) {
              return <ul className="list-disc pl-5 my-2 space-y-1.5 text-[#d4e4fa]">{children}</ul>;
            },
            ol({ children }) {
              return <ol className="list-decimal pl-5 my-2 space-y-2 text-[#d4e4fa]">{children}</ol>;
            },
            li({ children }) {
              return <li className="leading-relaxed pl-1 text-[#d4e4fa]">{children}</li>;
            },
            strong({ children }) {
              return <strong className="font-semibold text-white">{children}</strong>;
            },
            h1({ children }) {
              return <h1 className="text-base font-bold text-white mb-2">{children}</h1>;
            },
            h2({ children }) {
              return <h2 className="text-sm font-bold text-[#4edea3] mb-1.5">{children}</h2>;
            },
            h3({ children }) {
              return <h3 className="text-xs font-bold text-[#4edea3] uppercase tracking-wider mb-1">{children}</h3>;
            },
            table({ children }) {
              return (
                <div className="overflow-x-auto my-3 rounded-xl border border-[#2d4259] shadow-inner">
                  <table className="min-w-full text-xs text-left divide-y divide-[#2d4259] bg-[#0c1827]">
                    {children}
                  </table>
                </div>
              );
            },
            thead({ children }) {
              return <thead className="bg-[#102235] text-[#4edea3] font-semibold">{children}</thead>;
            },
            th({ children }) {
              return <th className="px-3.5 py-2.5 border-b border-[#2d4259] text-xs font-bold">{children}</th>;
            },
            td({ children }) {
              return <td className="px-3.5 py-2.5 border-b border-[#1e3146] text-[#cbd5e1] text-xs">{children}</td>;
            },
            blockquote({ children }) {
              return (
                <blockquote className="border-l-4 border-[#10b981] pl-3 py-1 my-2 bg-[#10b981]/10 rounded-r-lg text-xs italic text-[#bbcabf]">
                  {children}
                </blockquote>
              );
            },
            a({ href, children }) {
              const isExternal = typeof href === "string" && /^https?:\/\//i.test(href);
              return (
                <a
                  href={href}
                  target={isExternal ? "_blank" : undefined}
                  rel={isExternal ? "noopener noreferrer" : undefined}
                  className="text-[#4edea3] underline font-medium hover:text-[#6ee7b7]"
                >
                  {children}
                </a>
              );
            },
            code({ node, inline, className, children, ...props }) {
              return !inline ? (
                <pre className="bg-[#091524] p-3 rounded-xl border border-[#1e3146] overflow-x-auto my-2 text-xs">
                  <code {...props}>{children}</code>
                </pre>
              ) : (
                <code className="bg-[#091524] px-1.5 py-0.5 rounded border border-[#1e3146] text-xs font-mono text-[#4edea3]" {...props}>
                  {children}
                </code>
              );
            },
          }}
        >
          {content}
        </ReactMarkdown>
      </div>
    </div>
  );
}
