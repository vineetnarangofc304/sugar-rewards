import React, { useState } from "react";
import { PageHead } from "@/components/common";
import { WaConnection } from "@/components/wa/WaConnection";
import { WaTestChat } from "@/components/wa/WaTestChat";
import { WaConversations, WaMessages } from "@/components/wa/WaInbox";

const TABS = [["connection", "Connection & Settings"], ["test", "Test Chat"], ["conversations", "Conversations"], ["messages", "Bot Messages"]];

export default function WhatsApp() {
  const [tab, setTab] = useState("connection");
  return (
    <div>
      <PageHead overline="WhatsApp · Beauty Club Bot" title="WhatsApp Bot" desc="The Beauty Club journey on your WhatsApp number via Karix: language choice, registration, QR scans, balance, UPI and product redemption, orders, help and opt-out. All 5 languages can be edited." />
      <div className="flex flex-wrap gap-2 mb-6">
        {TABS.map(([id, label]) => <button key={id} data-testid={`wa-tab-${id}`} onClick={() => setTab(id)} className={`px-3.5 py-2 rounded-lg text-sm font-semibold transition-colors ${tab === id ? "tnp-gradient text-white" : "bg-white border border-slate-200 text-slate-600 hover:border-violet-300"}`}>{label}</button>)}
      </div>
      {tab === "connection" && <WaConnection />}
      {tab === "test" && <WaTestChat />}
      {tab === "conversations" && <WaConversations />}
      {tab === "messages" && <WaMessages />}
    </div>
  );
}
