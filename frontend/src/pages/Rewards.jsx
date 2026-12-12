import React, { useEffect, useState } from "react";
import api, { formatApiError } from "@/lib/api";
import { useApp } from "@/context/AppContext";
import { PageHead, Loading, Pill, BrandDot } from "@/components/common";
import { toast } from "sonner";
import { Plus, X } from "lucide-react";

const Modal = ({ title, onClose, children, testid }) => (
  <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4" onClick={onClose}>
    <div data-testid={testid} className="w-full max-w-md bg-white rounded-xl p-6" onClick={(e) => e.stopPropagation()}>
      <div className="flex justify-between mb-4"><h3 className="text-lg font-bold font-head">{title}</h3><button data-testid={`${testid}-close`} onClick={onClose}><X size={18} className="text-slate-400" /></button></div>
      {children}
    </div>
  </div>
);
const inp = "w-full mt-1 px-3 py-2 rounded-lg border border-slate-200 text-sm";

const RewardForm = ({ brands, initial, onDone, onClose }) => {
  const [f, setF] = useState(initial || { brand_id: brands[0]?.id, name: "", description: "", points_required: "", stock: "" });
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (busy) return;
    if (!/^\d+$/.test(String(f.points_required)) || !/^\d+$/.test(String(f.stock))) { toast.error("Points and stock must be whole numbers"); return; }
    setBusy(true);
    try {
      const body = { name: f.name, description: f.description, points_required: parseInt(f.points_required, 10), stock: parseInt(f.stock, 10) };
      if (initial) await api.patch(`/rewards/${initial.id}`, body); else await api.post("/rewards", { ...body, brand_id: f.brand_id });
      toast.success("Reward saved"); onDone();
    } catch (e) { toast.error(formatApiError(e.response?.data?.detail)); } finally { setBusy(false); }
  };
  return (
    <Modal title={initial ? "Edit reward" : "Add reward"} onClose={onClose} testid="reward-modal">
      <div className="space-y-3 text-sm">
        {!initial && <div><label className="text-xs font-semibold text-slate-600">Brand</label><select data-testid="reward-brand" value={f.brand_id} onChange={(e) => setF({ ...f, brand_id: e.target.value })} className={inp}>{brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></div>}
        <div><label className="text-xs font-semibold text-slate-600">Name (max 24 characters, shown in WhatsApp)</label><input data-testid="reward-name" maxLength={24} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} className={inp} /></div>
        <div><label className="text-xs font-semibold text-slate-600">Description</label><textarea data-testid="reward-description" rows={3} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} className={inp} /></div>
        <div className="grid grid-cols-2 gap-3">
          <div><label className="text-xs font-semibold text-slate-600">Points required</label><input data-testid="reward-points" inputMode="numeric" value={f.points_required} onChange={(e) => setF({ ...f, points_required: e.target.value })} className={inp} /></div>
          <div><label className="text-xs font-semibold text-slate-600">Stock</label><input data-testid="reward-stock" inputMode="numeric" value={f.stock} onChange={(e) => setF({ ...f, stock: e.target.value })} className={inp} /></div>
        </div>
        <button data-testid="reward-submit" disabled={busy} onClick={submit} className="w-full tnp-gradient text-white font-semibold py-2.5 rounded-lg disabled:opacity-60">{busy ? "Saving…" : "Save reward"}</button>
      </div>
    </Modal>
  );
};

const DispatchForm = ({ order, onDone, onClose }) => {
  const [f, setF] = useState({ courier: "", tracking_id: "" });
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try { await api.post(`/orders/${order.id}/status`, { status: "dispatched", ...f }); toast.success("Marked dispatched · member notified"); onDone(); }
    catch (e) { toast.error(formatApiError(e.response?.data?.detail)); } finally { setBusy(false); }
  };
  return (
    <Modal title={`Dispatch ${order.order_no}`} onClose={onClose} testid="dispatch-modal">
      <div className="space-y-3 text-sm">
        <div><label className="text-xs font-semibold text-slate-600">Courier</label><input data-testid="dispatch-courier" value={f.courier} onChange={(e) => setF({ ...f, courier: e.target.value })} className={inp} /></div>
        <div><label className="text-xs font-semibold text-slate-600">Tracking number</label><input data-testid="dispatch-tracking" value={f.tracking_id} onChange={(e) => setF({ ...f, tracking_id: e.target.value })} className={inp} /></div>
        <button data-testid="dispatch-submit" disabled={busy || !f.courier.trim() || !f.tracking_id.trim()} onClick={go} className="w-full tnp-gradient text-white font-semibold py-2.5 rounded-lg disabled:opacity-50">Mark dispatched</button>
      </div>
    </Modal>
  );
};

export default function Rewards() {
  const { selectedBrand, brands } = useApp();
  const [rewards, setRewards] = useState(null);
  const [orders, setOrders] = useState([]);
  const [form, setForm] = useState(null);
  const [dispatch, setDispatch] = useState(null);
  const [coupons, setCoupons] = useState([]);
  const q = selectedBrand === "ALL" ? "" : `?brand=${selectedBrand}`;
  const load = () => { api.get(`/rewards${q}`).then((r) => setRewards(r.data)); api.get(`/orders${q}`).then((r) => setOrders(r.data)); api.get(`/coupons${q}`).then((r) => setCoupons(r.data)).catch(() => setCoupons([])); };
  useEffect(load, [selectedBrand]);
  const setStatus = async (o, status) => {
    if (status === "cancelled" && !window.confirm(`Cancel ${o.order_no}? ${o.points} points go back to the member and stock is restored.`)) return;
    try { await api.post(`/orders/${o.id}/status`, { status }); toast.success(`Order ${status} · member notified`); load(); }
    catch (e) { toast.error(formatApiError(e.response?.data?.detail)); }
  };
  const toggle = async (r) => { try { await api.patch(`/rewards/${r.id}`, { active: !r.active }); load(); } catch (e) { toast.error(formatApiError(e.response?.data?.detail)); } };
  if (!rewards) return <Loading />;
  return (
    <div>
      <PageHead overline="Reward Catalogue" title="Rewards & Orders" desc="Products members can order with points in WhatsApp. Orders reserve points; cancelling an order refunds the points and restores stock."
        actions={<button data-testid="add-reward-btn" onClick={() => setForm({})} className="flex items-center gap-2 tnp-gradient text-white font-semibold px-4 py-2.5 rounded-lg"><Plus size={16} /> Add reward</button>} />
      <div className="bg-white rounded-xl border border-slate-200 p-6 mb-6 overflow-x-auto">
        <h3 className="font-semibold font-head mb-3">Catalogue</h3>
        <table className="w-full text-sm" data-testid="rewards-table">
          <thead className="text-slate-400 text-xs uppercase"><tr><th className="text-left py-2">Reward</th><th className="text-left">Brand</th><th className="text-right">Points</th><th className="text-right">Stock</th><th className="text-left pl-4">Status</th><th></th></tr></thead>
          <tbody>{rewards.map((r) => (
            <tr key={r.id} data-testid={`reward-row-${r.id}`} className="border-t border-slate-100">
              <td className="py-2"><div className="font-medium">{r.name}</div><div className="text-xs text-slate-400 truncate max-w-xs">{r.description}</div></td>
              <td><BrandDot id={r.brand_id} />{r.brand_id}</td><td className="text-right font-semibold text-violet-600">{r.points_required}</td>
              <td className={`text-right ${r.stock === 0 ? "text-rose-600 font-semibold" : ""}`}>{r.stock}</td>
              <td className="pl-4"><Pill status={r.active ? "active" : "draft"}>{r.active ? "active" : "hidden"}</Pill></td>
              <td className="text-right space-x-3 text-xs font-semibold whitespace-nowrap">
                <button data-testid={`reward-edit-${r.id}`} onClick={() => setForm(r)} className="text-violet-600">Edit</button>
                <button data-testid={`reward-toggle-${r.id}`} onClick={() => toggle(r)} className="text-slate-500">{r.active ? "Hide" : "Show"}</button>
              </td>
            </tr>))}</tbody>
        </table>
        {rewards.length === 0 && <p className="text-sm text-slate-400 py-6 text-center">No rewards yet. Members see "New rewards are coming soon".</p>}
      </div>
      <div className="bg-white rounded-xl border border-slate-200 p-6 overflow-x-auto">
        <h3 className="font-semibold font-head mb-3">Orders</h3>
        <table className="w-full text-sm" data-testid="orders-table">
          <thead className="text-slate-400 text-xs uppercase"><tr><th className="text-left py-2">Order</th><th className="text-left">Member</th><th className="text-left">Reward</th><th className="text-right">Points</th><th className="text-left pl-4">Address</th><th className="text-left">Status</th><th></th></tr></thead>
          <tbody>{orders.map((o) => (
            <tr key={o.id} data-testid={`order-row-${o.id}`} className="border-t border-slate-100 align-top">
              <td className="py-2 font-mono text-xs">{o.order_no}{o.demo && <div className="text-[10px] text-amber-600">TEST</div>}<div className="text-slate-400">{String(o.created_at).slice(0, 10)}</div></td>
              <td><div>{o.customer_name}</div><div className="text-xs text-slate-400 font-mono">{o.phone}</div></td>
              <td>{o.product_name}</td><td className="text-right">{o.points}</td>
              <td className="pl-4 text-xs text-slate-500 max-w-[220px]">{[o.address.house_no, o.address.area, o.address.city, o.address.state, o.address.pincode].filter(Boolean).join(", ")}{o.address.landmark && o.address.landmark !== "—" ? ` · ${o.address.landmark}` : ""}</td>
              <td><Pill status={o.status === "delivered" ? "succeeded" : o.status === "cancelled" ? "failed" : "processing"}>{o.status}</Pill>{o.tracking_id && <div className="text-[10px] text-slate-400">{o.courier} · {o.tracking_id}</div>}</td>
              <td className="text-right space-x-2 text-xs font-semibold whitespace-nowrap">
                {o.status === "placed" && <button data-testid={`order-dispatch-${o.id}`} onClick={() => setDispatch(o)} className="text-violet-600">Dispatch</button>}
                {o.status === "dispatched" && <button data-testid={`order-deliver-${o.id}`} onClick={() => setStatus(o, "delivered")} className="text-emerald-600">Delivered</button>}
                {["placed", "dispatched"].includes(o.status) && <button data-testid={`order-cancel-${o.id}`} onClick={() => setStatus(o, "cancelled")} className="text-rose-600">Cancel</button>}
              </td>
            </tr>))}</tbody>
        </table>
        {orders.length === 0 && <p className="text-sm text-slate-400 py-6 text-center">No orders yet.</p>}
      </div>
      <div className="bg-white rounded-xl border border-slate-200 p-6 mt-6 overflow-x-auto">
        <h3 className="font-semibold font-head mb-3">Coupons issued on scan</h3>
        <table className="w-full text-sm" data-testid="coupons-table">
          <thead className="text-slate-400 text-xs uppercase"><tr><th className="text-left py-2">Code</th><th className="text-left">Mobile</th><th className="text-left">Offer</th><th className="text-left">Valid till</th><th className="text-left">Issued</th></tr></thead>
          <tbody>{coupons.map((c) => (
            <tr key={c.id} data-testid={`coupon-row-${c.code}`} className="border-t border-slate-100">
              <td className="py-2 font-mono font-semibold text-violet-700">{c.code}{c.demo && <span className="ml-2 text-[10px] text-amber-600">TEST</span>}</td>
              <td className="font-mono text-xs">{c.phone}</td><td className="text-xs text-slate-600 max-w-xs truncate">{c.offer}</td>
              <td className="text-xs">{String(c.expires_at).slice(0, 10)}</td><td className="text-xs text-slate-400">{String(c.created_at).slice(0, 10)}</td>
            </tr>))}</tbody>
        </table>
        {coupons.length === 0 && <p className="text-sm text-slate-400 py-6 text-center">No coupons yet.</p>}
      </div>
      {form && <RewardForm brands={brands} initial={form.id ? form : null} onClose={() => setForm(null)} onDone={() => { setForm(null); load(); }} />}
      {dispatch && <DispatchForm order={dispatch} onClose={() => setDispatch(null)} onDone={() => { setDispatch(null); load(); }} />}
    </div>
  );
}
