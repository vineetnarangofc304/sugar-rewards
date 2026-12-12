import React, { useEffect, useState } from "react";
import api, { formatApiError } from "@/lib/api";
import { Loading } from "@/components/common";
import { toast } from "sonner";
import { CheckCircle2, XCircle, Copy } from "lucide-react";

const BASE = process.env.REACT_APP_BACKEND_URL;

const StatusRow = ({ ok, label, hint, testid }) => (
  <div data-testid={testid} className="flex items-start gap-3 py-2.5 border-b border-slate-100 last:border-0">
    {ok ? <CheckCircle2 size={18} className="text-emerald-500 shrink-0 mt-0.5" /> : <XCircle size={18} className="text-rose-400 shrink-0 mt-0.5" />}
    <div><div className="text-sm font-medium text-slate-800">{label}</div>{hint && <div className="text-xs text-slate-500">{hint}</div>}</div>
  </div>
);

const UrlBox = ({ label, url, testid }) => (
  <div className="mt-3">
    <div className="text-xs font-semibold text-slate-600 mb-1">{label}</div>
    <div className="flex gap-2">
      <code data-testid={testid} className="flex-1 text-[11px] bg-slate-50 border border-slate-200 rounded-lg px-3 py-2 break-all">{url}</code>
      <button data-testid={`${testid}-copy`} onClick={() => { navigator.clipboard.writeText(url); toast.success("Copied"); }} className="px-3 border border-slate-200 rounded-lg text-slate-500 hover:text-violet-600"><Copy size={14} /></button>
    </div>
  </div>
);

const FIELDS = [
  ["sender_number", "WhatsApp business number", "text"], ["support_number", "Support number", "text"],
  ["support_hours", "Support hours", "text"], ["support_email", "Support email", "text"],
  ["display_brand_name", "Brand name shown in messages", "text"], ["public_app_url", "App web address for Beauty Club links (blank = automatic)", "text"],
  ["coupon_offer_text", "Coupon offer text", "text"], ["coupon_prefix", "Coupon code prefix", "text"], ["coupon_valid_days", "Coupon valid for (days)", "number"], ["tnc_link", "Terms & Conditions link", "text"], ["delivery_days", "Delivery estimate (working days)", "number"],
  ["scan_limit_per_day", "Max scans per member per day", "number"], ["upi_limit_rupees", "Max UPI redemption per month (₹)", "number"],
  ["upi_lock_hours", "UPI pause after 3 wrong IDs (hours)", "number"], ["inactivity_minutes", "Inactivity reminder after (minutes)", "number"],
  ["reg_reminder_hours", "Incomplete-registration reminder after (hours)", "number"], ["maintenance_minutes", "Maintenance message minutes", "number"],
];

export const WaConnection = () => {
  const [st, setSt] = useState(null);
  const [s, setS] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = () => { api.get("/wa/status").then((r) => setSt(r.data)); api.get("/wa/settings").then((r) => setS({ ...r.data, non_serviceable_pincodes: (r.data.non_serviceable_pincodes || []).join(", ") })); };
  useEffect(load, []);
  if (!st || !s) return <Loading />;
  const save = async () => {
    setBusy(true);
    try {
      const body = {}; FIELDS.forEach(([k, , t]) => { body[k] = t === "number" ? Number(s[k]) : s[k]; });
      body.enabled = s.enabled; body.maintenance_mode = s.maintenance_mode; body.upi_enabled = s.upi_enabled; body.coupon_enabled = s.coupon_enabled; body.non_serviceable_pincodes = s.non_serviceable_pincodes;
      await api.patch("/wa/settings", body); toast.success("Bot settings saved"); load();
    } catch (e) { toast.error(formatApiError(e.response?.data?.detail)); } finally { setBusy(false); }
  };
  return (
    <div className="grid lg:grid-cols-5 gap-6">
      <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-6">
        <div className="flex items-center justify-between mb-3">
          <h3 className="font-semibold font-head text-slate-800">Connection</h3>
          <span data-testid="wa-live-badge" className={`text-xs font-bold px-2.5 py-1 rounded-full ${st.live ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700"}`}>{st.live ? "LIVE" : "NOT LIVE"}</span>
        </div>
        <StatusRow testid="wa-status-karix" ok={st.karix_api_key} label="Karix API key" hint={st.karix_api_key ? "Saved securely" : "Add KARIX_API_KEY to send replies"} />
        <StatusRow testid="wa-status-dn" ok={st.karix_dn_rule_id} label="Karix delivery-report rule ID" hint="Optional: needed for delivered/read ticks" />
        <StatusRow testid="wa-status-rzp" ok={st.razorpayx} label="RazorpayX payouts" hint={st.razorpayx ? `Keys saved (${st.razorpayx_mode} mode) · UPI redemption ${st.upi_enabled ? "ON" : "OFF"}` : "Members see 'Redemption temporarily unavailable' for UPI until keys are added"} />
        <StatusRow testid="wa-status-rzp-webhook" ok={st.razorpayx_webhook_secret} label="RazorpayX webhook secret" hint="Needed for success / failure messages" />
        <UrlBox testid="wa-karix-webhook-url" label="Give this incoming-message URL to Karix" url={`${BASE}${st.karix_webhook_path}`} />
        <UrlBox testid="wa-rzp-webhook-url" label="Add this URL in RazorpayX → Webhooks (payout events)" url={`${BASE}${st.razorpayx_webhook_path}`} />
      </div>
      <div className="lg:col-span-3 bg-white rounded-xl border border-slate-200 p-6">
        <h3 className="font-semibold font-head text-slate-800 mb-4">Bot settings</h3>
        <div className="flex flex-wrap gap-6 mb-4 text-sm">
          <label className="flex items-center gap-2"><input data-testid="wa-enabled-toggle" type="checkbox" checked={!!s.enabled} onChange={(e) => setS({ ...s, enabled: e.target.checked })} /> Bot replies switched on</label>
          <label className="flex items-center gap-2"><input data-testid="wa-coupon-toggle" type="checkbox" checked={!!s.coupon_enabled} onChange={(e) => setS({ ...s, coupon_enabled: e.target.checked })} /> Coupon on each scan</label>
          <label className="flex items-center gap-2"><input data-testid="wa-upi-toggle" type="checkbox" checked={!!s.upi_enabled} onChange={(e) => setS({ ...s, upi_enabled: e.target.checked })} /> UPI redemption on</label>
          <label className="flex items-center gap-2"><input data-testid="wa-maintenance-toggle" type="checkbox" checked={!!s.maintenance_mode} onChange={(e) => setS({ ...s, maintenance_mode: e.target.checked })} /> Maintenance mode</label>
        </div>
        <div className="grid sm:grid-cols-2 gap-3">
          {FIELDS.map(([k, label, t]) => (
            <div key={k}><label className="text-xs font-semibold text-slate-600">{label}</label>
              <input data-testid={`wa-setting-${k}`} type={t} value={s[k] ?? ""} onChange={(e) => setS({ ...s, [k]: e.target.value })} className="w-full mt-1 px-3 py-2 rounded-lg border border-slate-200 text-sm" /></div>
          ))}
          <div className="sm:col-span-2"><label className="text-xs font-semibold text-slate-600">Non-serviceable pin codes (comma separated)</label>
            <textarea data-testid="wa-setting-pincodes" value={s.non_serviceable_pincodes} onChange={(e) => setS({ ...s, non_serviceable_pincodes: e.target.value })} rows={2} className="w-full mt-1 px-3 py-2 rounded-lg border border-slate-200 text-sm" /></div>
        </div>
        <button data-testid="wa-settings-save" disabled={busy} onClick={save} className="mt-4 tnp-gradient text-white font-semibold px-5 py-2.5 rounded-lg disabled:opacity-60">{busy ? "Saving…" : "Save settings"}</button>
      </div>
    </div>
  );
};
