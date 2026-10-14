import React, { useEffect, useState } from "react";
import api, { formatApiError } from "@/lib/api";
import { useApp } from "@/context/AppContext";
import { PageHead, Loading, Pill, BrandDot } from "@/components/common";
import { toast } from "sonner";
import { Plus, FlaskConical, X } from "lucide-react";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export default function Schemes() {
  const { selectedBrand, brands } = useApp();
  const [schemes, setSchemes] = useState(null);
  const [showNew, setShowNew] = useState(false);
  const [sim, setSim] = useState(null);
  const [form, setForm] = useState({ name: "", brand_id: "", bonus_type: "additive", bonus_points: 10, multiplier: 2, conditions: { days: [], categories: [], states: [] }, priority: 10, per_customer_cap: 5, total_budget_points: 50000, enabled: true });
  const [simInput, setSimInput] = useState({ brand_id: "brownsugar", category: "FACIAL KIT", base_points: 20, state: "", day: "Sat" });

  const load = () => { const b = selectedBrand === "ALL" ? "" : `?brand=${selectedBrand}`; api.get(`/schemes${b}`).then((r) => setSchemes(r.data)); };
  useEffect(() => { load(); }, [selectedBrand]);

  const create = async () => {
    try { await api.post("/schemes", { ...form, brand_id: form.brand_id || brands[0]?.id }); toast.success("Scheme created"); setShowNew(false); load(); }
    catch (e) { toast.error(formatApiError(e.response?.data?.detail)); }
  };
  const toggle = async (s) => { await api.patch(`/schemes/${s.id}`, { enabled: !s.enabled }); load(); };
  const runSim = async () => { const { data } = await api.post("/schemes/simulate", simInput); setSim(data); };

  return (
    <div>
      <PageHead overline="Scheme Engine" title="Loyalty Schemes" desc="Conditions combine by AND; highest-priority eligible scheme wins (no stacking by default). Multiplier applies to base points only."
        actions={<button data-testid="new-scheme-btn" onClick={() => { setForm({ ...form, brand_id: brands[0]?.id }); setShowNew(true); }} className="flex items-center gap-2 text-sm font-semibold text-white tnp-gradient px-3 py-2 rounded-lg"><Plus size={15} /> New Scheme</button>} />

      <div className="grid lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 space-y-3">
          {!schemes ? <Loading /> : schemes.map((s) => (
            <div key={s.id} data-testid={`scheme-${s.id}`} className="bg-white rounded-xl border border-slate-200 p-4 flex items-center justify-between">
              <div>
                <div className="flex items-center gap-2"><BrandDot id={s.brand_id} /><span className="font-semibold text-slate-800">{s.name}</span><Pill status={s.enabled ? "active" : "inactive"}>{s.enabled ? "Active" : "Paused"}</Pill></div>
                <div className="text-xs text-slate-500 mt-1">
                  {s.bonus_type === "multiplier" ? `${s.multiplier}× base points` : `+${s.bonus_points} bonus points`} · priority {s.priority}
                  {s.conditions?.days?.length ? ` · ${s.conditions.days.join("/")}` : ""}
                  {s.conditions?.categories?.length ? ` · ${s.conditions.categories.join(",")}` : ""}
                  {s.conditions?.states?.length ? ` · ${s.conditions.states.join(",")}` : ""}
                </div>
                <div className="text-[11px] text-slate-400 mt-1">Budget: {s.used_budget_points || 0} / {s.total_budget_points || 0} pts used</div>
              </div>
              <button data-testid={`scheme-toggle-${s.id}`} onClick={() => toggle(s)} className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${s.enabled ? "bg-amber-50 text-amber-700" : "bg-emerald-50 text-emerald-700"}`}>{s.enabled ? "Pause" : "Enable"}</button>
            </div>
          ))}
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-5 h-fit">
          <h3 className="font-semibold text-slate-800 mb-3 flex items-center gap-2 font-head"><FlaskConical size={16} className="text-violet-600" /> Scheme Simulator</h3>
          <div className="space-y-2 text-sm">
            <select value={simInput.brand_id} onChange={(e) => setSimInput({ ...simInput, brand_id: e.target.value })} className="w-full px-3 py-2 rounded-lg border border-slate-200">{brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select>
            <input value={simInput.category} onChange={(e) => setSimInput({ ...simInput, category: e.target.value })} placeholder="Category" className="w-full px-3 py-2 rounded-lg border border-slate-200" />
            <div className="flex gap-2">
              <input type="number" value={simInput.base_points} onChange={(e) => setSimInput({ ...simInput, base_points: parseInt(e.target.value) })} placeholder="Base pts" className="w-full px-3 py-2 rounded-lg border border-slate-200" />
              <select value={simInput.day} onChange={(e) => setSimInput({ ...simInput, day: e.target.value })} className="px-3 py-2 rounded-lg border border-slate-200">{DAYS.map((d) => <option key={d}>{d}</option>)}</select>
            </div>
            <input value={simInput.state} onChange={(e) => setSimInput({ ...simInput, state: e.target.value })} placeholder="State (optional)" className="w-full px-3 py-2 rounded-lg border border-slate-200" />
            <button data-testid="run-sim-btn" onClick={runSim} className="w-full tnp-gradient text-white font-semibold py-2 rounded-lg">Simulate</button>
          </div>
          {sim && (
            <div className="mt-4 bg-violet-50 border border-violet-100 rounded-lg p-3 text-sm">
              <div className="flex justify-between"><span>Base</span><span className="font-semibold">{sim.base}</span></div>
              <div className="flex justify-between"><span>Bonus</span><span className="font-semibold text-emerald-600">+{sim.bonus}</span></div>
              <div className="flex justify-between border-t border-violet-200 mt-1 pt-1"><span className="font-semibold">Total</span><span className="font-bold text-violet-700">{sim.total}</span></div>
              <div className="text-xs text-slate-500 mt-2">{sim.applied ? `Applied: ${sim.applied}` : sim.reason}</div>
              {sim.skipped?.length > 0 && <div className="text-[11px] text-slate-400">Skipped (lower priority): {sim.skipped.join(", ")}</div>}
            </div>
          )}
        </div>
      </div>

      {showNew && (
        <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4" onClick={() => setShowNew(false)}>
          <div className="w-full max-w-md bg-white rounded-xl p-6 fade-in max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between mb-4"><h3 className="text-lg font-bold font-head">New Scheme</h3><button onClick={() => setShowNew(false)}><X size={18} /></button></div>
            <div className="space-y-3 text-sm">
              <input data-testid="scheme-name-input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Scheme name" className="w-full px-3 py-2 rounded-lg border border-slate-200" />
              <select value={form.brand_id} onChange={(e) => setForm({ ...form, brand_id: e.target.value })} className="w-full px-3 py-2 rounded-lg border border-slate-200">{brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select>
              <div className="flex gap-2">
                <select value={form.bonus_type} onChange={(e) => setForm({ ...form, bonus_type: e.target.value })} className="px-3 py-2 rounded-lg border border-slate-200"><option value="additive">Additive</option><option value="multiplier">Multiplier</option></select>
                {form.bonus_type === "additive"
                  ? <input type="number" value={form.bonus_points} onChange={(e) => setForm({ ...form, bonus_points: parseInt(e.target.value) })} placeholder="Bonus pts" className="w-full px-3 py-2 rounded-lg border border-slate-200" />
                  : <input type="number" step="0.5" value={form.multiplier} onChange={(e) => setForm({ ...form, multiplier: parseFloat(e.target.value) })} placeholder="Multiplier" className="w-full px-3 py-2 rounded-lg border border-slate-200" />}
              </div>
              <div>
                <label className="text-xs font-semibold text-slate-600">Active days (OR)</label>
                <div className="flex flex-wrap gap-1 mt-1">
                  {DAYS.map((d) => <button key={d} onClick={() => setForm({ ...form, conditions: { ...form.conditions, days: form.conditions.days.includes(d) ? form.conditions.days.filter((x) => x !== d) : [...form.conditions.days, d] } })} className={`px-2 py-1 rounded text-xs ${form.conditions.days.includes(d) ? "bg-violet-600 text-white" : "bg-slate-100 text-slate-600"}`}>{d}</button>)}
                </div>
              </div>
              <input value={form.conditions.categories.join(",")} onChange={(e) => setForm({ ...form, conditions: { ...form.conditions, categories: e.target.value.split(",").map((x) => x.trim()).filter(Boolean) } })} placeholder="Categories (comma-separated)" className="w-full px-3 py-2 rounded-lg border border-slate-200" />
              <input value={form.conditions.states.join(",")} onChange={(e) => setForm({ ...form, conditions: { ...form.conditions, states: e.target.value.split(",").map((x) => x.trim()).filter(Boolean) } })} placeholder="States (comma-separated, optional)" className="w-full px-3 py-2 rounded-lg border border-slate-200" />
              <div className="flex gap-2">
                <input type="number" value={form.priority} onChange={(e) => setForm({ ...form, priority: parseInt(e.target.value) })} placeholder="Priority" className="w-full px-3 py-2 rounded-lg border border-slate-200" />
                <input type="number" value={form.total_budget_points} onChange={(e) => setForm({ ...form, total_budget_points: parseInt(e.target.value) })} placeholder="Budget pts" className="w-full px-3 py-2 rounded-lg border border-slate-200" />
              </div>
              <button data-testid="scheme-create-btn" onClick={create} className="w-full tnp-gradient text-white font-semibold py-2.5 rounded-lg">Create scheme</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
