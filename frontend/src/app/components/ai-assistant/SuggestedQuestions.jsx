// SuggestedQuestions.jsx – hard‑coded cards for Phase 3 MCP tools
"use client";

import React from "react";

/**
 * Props:
 *   - onSelect: function(message:string) – called when a card is clicked
 */
export default function SuggestedQuestions({ onSelect }) {
  const suggestions = [
    "Show all products",
    "Find products with low stock",
    "Show recent invoices",
    "Find customer information",
    "Check product availability",
  ];

  return (
    <div className="flex flex-wrap gap-3 mt-4">
      {suggestions.map((txt, i) => (
        <button
          key={i}
          onClick={() => onSelect(txt)}
          className="p-3 bg-[#1c2b3c] hover:bg-[#1e2d3e] text-[#d4e4fa] rounded-lg text-sm transition"
        >
          {txt}
        </button>
      ))}
    </div>
  );
}

