import React, { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import axios from "axios";
import { HomeCard } from "../components/club/HomeCard";
import { InstallPrompt } from "../components/club/InstallPrompt";
import { Send, ArrowLeft, MoreVertical, CheckCheck, Sparkles } from "lucide-react";

const API = `${process.env.REACT_APP_BACKEND_URL}/api/club`;
const WALL = "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='80' height='80' viewBox='0 0 80 80'%3E%3Cg fill='%23d6cfc4' fill-opacity='0.35'%3E%3Ccircle cx='10' cy='10' r='2'/%3E%3Ccircle cx='50' cy='30' r='1.5'/%3E%3Ccircle cx='30' cy='60' r='2'/%3E%3Ccircle cx='70' cy='70' r='1.5'/%3E%3C/g%3E%3C/svg%3E\")";
const time = (at) => (at ? new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "");
const fmt = (t) => String(t || "").split(/(\*[^*]+\*)/g).map((p, i) => (p.startsWith("*") && p.endsWith("*") ? <b key={i}>{p.slice(1, -1)}</b> : p));

const Msg = ({ m, onTap, last, busy, i }) => {
  const me = m.direction === "in";
  const live = last && !busy;
  return (
    <div className={`flex ${me ? "justify-end" : "justify-start"} club-pop`}>
      <div data-testid={`club-msg-${i}`} className={`relative max-w-[85%] sm:max-w-[70%] rounded-lg px-2.5 pt-1.5 pb-1 text-[14.5px] leading-snug shadow-[0_1px_0.5px_rgba(11,20,26,.13)] ${me ? "bg-[#d9fdd3] rounded-tr-none" : "bg-white rounded-tl-none"}`}>
        {m.key === "ai_answer" && <div className="flex items-center gap-1 text-[11px] font-semibold text-[#008069] mb-0.5"><Sparkles size={11} /> Beauty Club assistant</div>}
        <div className="whitespace-pre-wrap break-words text-[#111b21]">{fmt(m.text)}</div>
        <div className="flex justify-end items-center gap-1 text-[11px] text-[#667781] -mb-0.5 mt-0.5">{time(m.at)}{me && <CheckCheck size={14} className="text-[#53bdeb]" />}</div>
        {!me && (m.buttons || []).length > 0 && (
          <div className="-mx-2.5 mt-1 border-t border-[#e9edef] flex flex-col">
            {m.buttons.map((b) => <button key={b.id} data-testid={`club-btn-${b.id}`} disabled={!live} onClick={() => onTap(b)} className="py-2 text-[#00a884] text-[14px] font-medium border-b border-[#e9edef] last:border-0 disabled:text-[#8696a0] hover:bg-[#f5f6f6] transition-colors">{b.title}</button>)}
          </div>
        )}
        {!me && m.list && (
          <div className="-mx-2.5 mt-1 border-t border-[#e9edef]">
            {m.list.rows.map((r) => (
              <button key={r.id} data-testid={`club-row-${r.id}`} disabled={!live} onClick={() => onTap(r)} className="w-full text-left px-3 py-2 border-b border-[#e9edef] last:border-0 hover:bg-[#f5f6f6] disabled:opacity-60 transition-colors">
                <div className="text-[14px] text-[#111b21]">{r.title}</div>{r.description && <div className="text-[12px] text-[#667781]">{r.description}</div>}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

const useToken = () => {
  const { token: t } = useParams();
  if (t !== "me") return t;
  return localStorage.getItem("club_token") || new URLSearchParams(window.location.search).get("t");
};

const useManifest = (token) => useEffect(() => {
  const add = (tag, attrs) => { const el = document.createElement(tag); Object.assign(el, attrs); el.dataset.club = "1"; document.head.appendChild(el); };
  add("link", { rel: "manifest", href: `${API}/${token}/manifest.json` });
  add("link", { rel: "apple-touch-icon", href: "/club-icon-180.png" });
  add("meta", { name: "apple-mobile-web-app-capable", content: "yes" });
  add("meta", { name: "apple-mobile-web-app-title", content: "Beauty Club" });
  const tc = document.querySelector('meta[name="theme-color"]'), old = tc?.content;
  if (tc) tc.content = "#008069";
  return () => { document.querySelectorAll("[data-club]").forEach((e) => e.remove()); if (tc) tc.content = old; };
}, [token]);

export default function ClubChat() {
  const token = useToken();
  useManifest(token);
  const [info, setInfo] = useState(null);
  const [msgs, setMsgs] = useState([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const end = useRef(null);

  useEffect(() => { document.title = "Beauty Club · WhatsApp"; axios.get(`${API}/${token}`).then((r) => { localStorage.setItem("club_token", token); setInfo(r.data); setMsgs(r.data.messages); }).catch((e) => setErr(e.response?.data?.detail || "This link is not valid.")); }, [token]);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs, busy]);

  const send = async (body, shown) => {
    if (busy) return;
    setBusy(true);
    setMsgs((m) => [...m, { id: `me-${Date.now()}`, direction: "in", text: shown, at: new Date().toISOString() }]);
    try {
      const { data } = await axios.post(`${API}/${token}/message`, body);
      const now = new Date().toISOString();
      setInfo((i) => ({ ...i, summary: data.summary }));
      setMsgs((m) => [...m, ...data.replies.map((r, k) => ({ ...r, id: `r-${Date.now()}-${k}`, direction: "out", at: now }))]);
    } catch (e) {
      setMsgs((m) => [...m, { id: `e-${Date.now()}`, direction: "out", text: e.response?.data?.detail || "Couldn't send. Please check your connection and try again.", at: new Date().toISOString() }]);
    } finally { setBusy(false); }
  };
  const submit = () => { const t = text.trim(); if (t) { setText(""); send({ text: t }, t); } };
  const lastOut = msgs.map((m) => m.direction).lastIndexOf("out");

  if (err) return (
    <div className="h-[100dvh] flex items-center justify-center bg-[#efeae2] p-6"><div data-testid="club-error" className="bg-white rounded-xl p-6 max-w-sm text-center shadow"><div className="text-lg font-semibold text-[#111b21] mb-2">Beauty Club</div><p className="text-sm text-[#667781]">{err}</p></div></div>
  );

  return (
    <div data-testid="club-chat" className="h-[100dvh] flex flex-col bg-[#efeae2]" style={{ backgroundImage: WALL, fontFamily: "'Segoe UI', Helvetica, Arial, sans-serif" }}>
      <style>{`@keyframes clubpop{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}.club-pop{animation:clubpop .22s ease-out both}@keyframes dot{0%,80%,100%{opacity:.3}40%{opacity:1}}`}</style>
      <header className="flex items-center gap-3 px-3 py-2.5 bg-[#008069] text-white shadow-md z-10">
        <ArrowLeft size={22} className="opacity-90" />
        <div className="w-10 h-10 rounded-full bg-gradient-to-br from-[#f9a8d4] to-[#be185d] flex items-center justify-center font-bold text-sm">BC</div>
        <div className="flex-1 min-w-0">
          <div data-testid="club-title" className="font-semibold text-[16px] leading-tight truncate">Beauty Club · {info?.brand || "Brown Sugar"}</div>
          <div className="text-[12.5px] opacity-85">{busy ? "typing…" : "online"}</div>
        </div>
        <MoreVertical size={20} className="opacity-90" />
      </header>
      <InstallPrompt />
      <HomeCard s={info?.summary} />
      <main data-testid="club-thread" className="flex-1 overflow-y-auto px-3 sm:px-[8%] py-3 space-y-1.5">
        <div className="flex justify-center mb-2"><span className="text-[12px] bg-[#ffeecd] text-[#54656f] px-3 py-1.5 rounded-lg shadow-sm text-center">🔒 Your Beauty Club chat. Points, rewards and orders, all in one place.</span></div>
        {!info && <div className="text-center text-sm text-[#667781]">Loading…</div>}
        {msgs.map((m, i) => <Msg key={m.id} i={i} m={m} last={i === lastOut} busy={busy} onTap={(b) => send({ button_id: b.id, button_title: b.title }, b.title)} />)}
        {busy && <div className="flex"><div className="bg-white rounded-lg rounded-tl-none px-3 py-2.5 shadow-sm flex gap-1">{[0, 1, 2].map((d) => <span key={d} className="w-2 h-2 rounded-full bg-[#8696a0]" style={{ animation: `dot 1.2s ${d * 0.2}s infinite` }} />)}</div></div>}
        <div ref={end} />
      </main>
      <footer className="flex items-end gap-2 px-2 py-2 bg-[#f0f2f5]">
        <button data-testid="club-menu-chip" disabled={busy} onClick={() => send({ button_id: "btn_menu", button_title: "Menu" }, "Menu")} className="h-11 px-3 rounded-full bg-white text-[#008069] text-sm font-semibold shadow-sm disabled:opacity-50">Menu</button>
        <input data-testid="club-input" value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Enter" && submit()} placeholder="Message" className="flex-1 h-11 px-4 rounded-full bg-white text-[15px] outline-none shadow-sm" />
        <button data-testid="club-send" disabled={busy || !text.trim()} onClick={submit} className="w-11 h-11 rounded-full bg-[#00a884] text-white flex items-center justify-center disabled:opacity-60 transition-transform active:scale-95"><Send size={18} /></button>
      </footer>
    </div>
  );
}
