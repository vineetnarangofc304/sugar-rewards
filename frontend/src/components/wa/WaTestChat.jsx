import React, { useEffect, useRef, useState } from "react";
import api, { formatApiError } from "@/lib/api";
import { toast } from "sonner";
import { Send, Image } from "lucide-react";

const Bubble = ({ m, onTap, i }) => (
  <div className={`flex ${m.me ? "justify-end" : "justify-start"}`}>
    <div data-testid={`wa-test-msg-${i}`} className={`max-w-[80%] rounded-xl px-3 py-2 text-sm whitespace-pre-wrap shadow-sm ${m.me ? "bg-[#d9fdd3]" : m.key === "system_note" ? "bg-amber-50 text-amber-800 text-xs" : "bg-white"}`}>
      {m.text}
      {!m.me && m.key && m.key !== "system_note" && <div className="text-[10px] text-slate-400 mt-1">{m.key}</div>}
      {(m.buttons || []).length > 0 && <div className="mt-2 flex flex-col gap-1">{m.buttons.map((b) => <button key={b.id} data-testid={`wa-test-btn-${b.id}`} onClick={() => onTap(b)} className="text-[#027eb5] text-sm font-medium border-t border-slate-100 pt-1">{b.title}</button>)}</div>}
      {m.cta && <a data-testid="wa-test-cta" href={m.cta.url} target="_blank" rel="noreferrer" className="mt-2 block text-center text-[#027eb5] text-sm font-medium border-t border-slate-100 pt-1">↗ {m.cta.label}</a>}
      {m.list && <div className="mt-2 flex flex-col gap-1 border-t border-slate-100 pt-1">{m.list.rows.map((r) => <button key={r.id} data-testid={`wa-test-row-${r.id}`} onClick={() => onTap(r)} className="text-left text-[#027eb5] text-sm">• {r.title}{r.description ? ` · ${r.description}` : ""}</button>)}</div>}
    </div>
  </div>
);

export const WaTestChat = () => {
  const [phone, setPhone] = useState("");
  const [msgs, setMsgs] = useState([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef(null);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs]);

  const send = async (body, shown) => {
    if (busy) return;
    if (!/^\d{10}$/.test(phone)) { toast.error("Enter a 10-digit test mobile number first"); return; }
    setBusy(true);
    setMsgs((m) => [...m, { me: true, text: shown }]);
    try {
      const { data } = await api.post("/wa/test", { phone, ...body });
      setMsgs((m) => [...m, ...data.replies]);
    } catch (e) { toast.error(formatApiError(e.response?.data?.detail)); } finally { setBusy(false); }
  };
  const submit = () => { if (text.trim()) { send({ text: text.trim() }, text.trim()); setText(""); } };

  return (
    <div className="grid lg:grid-cols-3 gap-6">
      <div className="bg-white rounded-xl border border-slate-200 p-6 text-sm text-slate-600 space-y-3">
        <h3 className="font-semibold font-head text-slate-800">Test the bot</h3>
        <p>Acts like a member's first WhatsApp message: sending "CLAIM &lt;demo QR code&gt;" registers them, credits points, issues a coupon and returns the <b>Open Beauty Club</b> link. Replies are <b>not sent</b> on WhatsApp.</p>
        <p className="text-amber-700 bg-amber-50 rounded-lg p-3 text-xs">Registrations, QR scans and product orders made here are recorded as real data, marked as test. UPI checks and payouts run here only while RazorpayX uses TEST keys (no real money); with live keys they are skipped.</p>
        <label className="text-xs font-semibold text-slate-600">Test mobile number</label>
        <input data-testid="wa-test-phone" value={phone} onChange={(e) => setPhone(e.target.value.replace(/\D/g, "").slice(0, 10))} placeholder="10-digit number" className="w-full px-3 py-2 rounded-lg border border-slate-200" />
        <p className="text-xs text-slate-400">Try: "hi", "CLAIM &lt;QR code&gt;", "STOP", "START".</p>
        <button data-testid="wa-test-clear" onClick={() => setMsgs([])} className="text-xs text-slate-500 underline">Clear screen</button>
      </div>
      <div className="lg:col-span-2 rounded-xl border border-slate-200 overflow-hidden flex flex-col h-[560px]" style={{ background: "#efeae2" }}>
        <div className="bg-[#075e54] text-white px-4 py-3 text-sm font-semibold">Beauty Club · test chat</div>
        <div data-testid="wa-test-thread" className="flex-1 overflow-y-auto p-4 space-y-2">
          {msgs.map((m, i) => <Bubble key={i} i={i} m={m} onTap={(b) => send({ button_id: b.id, button_title: b.title }, b.title)} />)}
          <div ref={end} />
        </div>
        <div className="flex gap-2 p-3 bg-[#f0f2f5]">
          <button data-testid="wa-test-image" title="Send an image (tests non-text reply)" onClick={() => send({ kind: "image" }, "[image]")} className="px-3 text-slate-500"><Image size={18} /></button>
          <input data-testid="wa-test-input" value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Enter" && submit()} placeholder="Type a message" className="flex-1 px-4 py-2 rounded-full border-0 text-sm" />
          <button data-testid="wa-test-send" disabled={busy} onClick={submit} className="w-10 h-10 rounded-full bg-[#00a884] text-white flex items-center justify-center disabled:opacity-50"><Send size={16} /></button>
        </div>
      </div>
    </div>
  );
};
