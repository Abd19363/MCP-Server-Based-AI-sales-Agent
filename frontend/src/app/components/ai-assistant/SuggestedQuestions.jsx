// SuggestedQuestions.jsx – prompt chips covering ERP queries + Agentic Commerce flows
"use client";

import React from "react";

export default function SuggestedQuestions({ onSelect }) {
  const suggestions = [
    "Show all products",
    "I need something waterproof for a muddy mountain festival",
    "Show Shopify store products",
    "Sync Shopify to ERP",
    "View my cart",
    "Show recent invoices",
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
