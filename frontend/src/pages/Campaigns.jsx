import React, { useEffect, useState } from "react";
import api, { formatApiError } from "@/lib/api";
import { useApp } from "@/context/AppContext";
import { PageHead, Loading, Pill, BrandDot } from "@/components/common";
import { toast } from "sonner";
import { Plus, Send, Users as UsersIcon, X } from "lucide-react";

export default function Campaigns() {
  const { selectedBrand, brands } = useApp();
  const [camps, setCamps] = useState(null);
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState({ name: "", brand_id: "", channel: "whatsapp", template: "", segment: { consent: true } });

  const load = () => { const b = selectedBrand === "ALL" ? "" : `?brand=${selectedBrand}`; api.get(`/campaigns${b}`).then((r) => setCamps(r.data)); };
  useEffect(() => { load(); }, [selectedBrand]);

  const create = async () => { try { await api.post("/campaigns", { ...form, brand_id: form.brand_id || brands[0]?.id }); toast.success("Campaign drafted"); setShowNew(false); load(); } catch (e) { toast.error(formatApiError(e.response?.data?.detail)); } };
  const preview = async (c) => { const { data } = await api.post(`/campaigns/${c.id}/preview-audience`); toast.success(`Audience: ${data.audience_count} (consent-checked, deduplicated)`); load(); };
  const send = async (c) => { const { data } = await api.post(`/campaigns/${c.id}/send`); data.ok ? toast.success("Sent") : toast.warning(data.message); load(); };

  return (
    <div>
      <PageHead overline="Campaign Manager" title="Campaigns" desc="WhatsApp / SMS / RCS. Consent rechecked at dispatch. Live send blocked until provider credentials are configured."
        actions={<button data-testid="new-campaign-btn" onClick={() => { setForm({ ...form, brand_id: brands[0]?.id }); setShowNew(true); }} className="flex items-center gap-2 text-sm font-semibold text-white tnp-gradient px-3 py-2 rounded-lg"><Plus size={15} /> New Campaign</button>} />
      {!camps ? <Loading /> : (
        <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-4">
          {camps.map((c) => (
            <div key={c.id} data-testid={`campaign-${c.id}`} className="bg-white rounded-xl border border-slate-200 p-5">
              <div className="flex items-center justify-between mb-2"><div className="font-semibold text-slate-800">{c.name}</div><Pill status={c.status}>{c.status}</Pill></div>
              <div className="text-xs text-slate-500 mb-3"><BrandDot id={c.brand_id} />{c.brand_id} · {c.channel?.toUpperCase()} · audience {c.audience_count}</div>
              <div className="flex gap-2">
                <button data-testid={`campaign-preview-${c.id}`} onClick={() => preview(c)} className="flex-1 flex items-center justify-center gap-1.5 text-xs font-semibold text-violet-700 bg-violet-50 py-2 rounded-lg"><UsersIcon size={13} /> Preview audience</button>
                <button data-testid={`campaign-send-${c.id}`} onClick={() => send(c)} className="flex-1 flex items-center justify-center gap-1.5 text-xs font-semibold text-emerald-700 bg-emerald-50 py-2 rounded-lg"><Send size={13} /> Send</button>
              </div>
            </div>
          ))}
        </div>
      )}
      {showNew && (
        <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4" onClick={() => setShowNew(false)}>
          <div className="w-full max-w-md bg-white rounded-xl p-6 fade-in" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between mb-4"><h3 className="text-lg font-bold font-head">New Campaign</h3><button onClick={() => setShowNew(false)}><X size={18} /></button></div>
            <div className="space-y-3 text-sm">
              <input data-testid="campaign-name-input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Campaign name" className="w-full px-3 py-2 rounded-lg border border-slate-200" />
              <select value={form.brand_id} onChange={(e) => setForm({ ...form, brand_id: e.target.value })} className="w-full px-3 py-2 rounded-lg border border-slate-200">{brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select>
              <select value={form.channel} onChange={(e) => setForm({ ...form, channel: e.target.value })} className="w-full px-3 py-2 rounded-lg border border-slate-200"><option value="whatsapp">WhatsApp</option><option value="sms">SMS</option><option value="rcs">RCS</option></select>
              <input value={form.template} onChange={(e) => setForm({ ...form, template: e.target.value })} placeholder="Template name" className="w-full px-3 py-2 rounded-lg border border-slate-200" />
              <label className="flex items-center gap-2"><input type="checkbox" checked={form.segment.consent} onChange={(e) => setForm({ ...form, segment: { consent: e.target.checked } })} /> Marketing-consented customers only</label>
              <button data-testid="campaign-create-btn" onClick={create} className="w-full tnp-gradient text-white font-semibold py-2.5 rounded-lg">Create draft</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
