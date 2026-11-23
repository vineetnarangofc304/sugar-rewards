import React, { useEffect, useState } from "react";
import api, { formatApiError } from "@/lib/api";
import { Loading, Pill } from "@/components/common";
import { toast } from "sonner";

export const WaConversations = () => {
  const [list, setList] = useState(null);
  const [sel, setSel] = useState(null);
  const [thread, setThread] = useState([]);
  useEffect(() => { api.get("/wa/conversations").then((r) => setList(r.data)).catch(() => setList([])); }, []);
  const open = (c) => { setSel(c); if (c.raw_phone) api.get(`/wa/conversations/${encodeURIComponent(c.raw_phone)}`).then((r) => setThread(r.data)); };
  if (!list) return <Loading />;
  return (
    <div className="grid lg:grid-cols-3 gap-6">
      <div className="bg-white rounded-xl border border-slate-200 divide-y divide-slate-100 max-h-[600px] overflow-y-auto" data-testid="wa-conversation-list">
        {list.length === 0 && <p className="p-6 text-sm text-slate-400">No conversations yet.</p>}
        {list.map((c) => (
          <button key={c.phone} data-testid={`wa-conv-${c.phone}`} onClick={() => open(c)} className={`w-full text-left px-4 py-3 hover:bg-slate-50 ${sel?.phone === c.phone ? "bg-violet-50" : ""}`}>
            <div className="flex justify-between text-sm"><span className="font-semibold text-slate-800">{c.name || c.phone}</span>{c.test && <span className="text-[10px] text-amber-600">TEST</span>}</div>
            <div className="text-xs text-slate-500 truncate">{c.last_text}</div>
            <div className="text-[10px] text-slate-400">{c.phone} · {c.count} msgs · {String(c.last_at).slice(0, 16).replace("T", " ")}</div>
          </button>
        ))}
      </div>
      <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-4 max-h-[600px] overflow-y-auto" data-testid="wa-conversation-thread">
        {!sel ? <p className="text-sm text-slate-400 p-4">Select a conversation.</p> : thread.map((m) => (
          <div key={m.id} className={`flex mb-2 ${m.direction === "in" ? "justify-start" : "justify-end"}`}>
            <div className={`max-w-[75%] rounded-xl px-3 py-2 text-sm whitespace-pre-wrap ${m.direction === "in" ? "bg-slate-100" : "bg-[#d9fdd3]"}`}>
              {m.text}
              <div className="text-[10px] text-slate-400 mt-1 flex gap-2 items-center">{String(m.at).slice(11, 16)} {m.direction === "out" && <Pill status={m.status === "sent" ? "active" : m.status === "failed" ? "failed" : "draft"}>{m.delivery_status || m.status}</Pill>}</div>
              {m.error && <div className="text-[10px] text-rose-500">{m.error}</div>}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};

export const WaMessages = () => {
  const [data, setData] = useState(null);
  const [lang, setLang] = useState("en");
  const [q, setQ] = useState("");
  const [edit, setEdit] = useState({});
  const load = () => api.get("/wa/templates").then((r) => setData(r.data));
  useEffect(() => { load(); }, []);
  if (!data) return <Loading />;
  const save = async (key, text) => {
    try { await api.put(`/wa/templates/${key}/${lang}`, { text }); toast.success(text ? "Message saved" : "Reset to default"); setEdit((e) => ({ ...e, [key]: undefined })); load(); }
    catch (e) { toast.error(formatApiError(e.response?.data?.detail)); }
  };
  const rows = data.templates.filter((t) => t.key.includes(q.toLowerCase()) || t.texts[lang].default.toLowerCase().includes(q.toLowerCase()));
  return (
    <div>
      <div className="flex flex-wrap gap-2 mb-4 items-center">
        {Object.entries(data.languages).map(([k, v]) => <button key={k} data-testid={`wa-lang-${k}`} onClick={() => setLang(k)} className={`px-3 py-1.5 rounded-lg text-sm font-semibold ${lang === k ? "tnp-gradient text-white" : "bg-white border border-slate-200 text-slate-600"}`}>{v}</button>)}
        <input data-testid="wa-template-search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search messages" className="ml-auto px-3 py-2 rounded-lg border border-slate-200 text-sm w-60" />
      </div>
      <p className="text-xs text-slate-400 mb-3">Words in curly brackets, like {"{name}"} or {"{balance}"}, are filled in automatically. Keep them as they are.</p>
      <div className="space-y-3">
        {rows.map((t) => {
          const cur = t.texts[lang];
          const val = edit[t.key] ?? cur.override ?? cur.default;
          return (
            <div key={t.key} data-testid={`wa-template-${t.key}`} className="bg-white rounded-xl border border-slate-200 p-4">
              <div className="flex items-center justify-between mb-2"><span className="font-mono text-xs font-semibold text-violet-700">{t.key}</span>{cur.override && <span className="text-[10px] text-emerald-600 font-semibold">EDITED</span>}</div>
              <textarea data-testid={`wa-template-text-${t.key}`} value={val} onChange={(e) => setEdit({ ...edit, [t.key]: e.target.value })} rows={Math.min(8, val.split("\n").length + 1)} className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm" />
              <div className="flex gap-2 mt-2">
                <button data-testid={`wa-template-save-${t.key}`} disabled={edit[t.key] === undefined} onClick={() => save(t.key, edit[t.key])} className="text-xs font-semibold tnp-gradient text-white px-3 py-1.5 rounded-lg disabled:opacity-40">Save</button>
                {cur.override && <button data-testid={`wa-template-reset-${t.key}`} onClick={() => save(t.key, "")} className="text-xs font-semibold border border-slate-200 px-3 py-1.5 rounded-lg text-slate-600">Reset to default</button>}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
