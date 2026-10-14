import React, { useEffect, useState } from "react";
import api, { formatApiError } from "@/lib/api";
import { PageHead, Loading, Pill } from "@/components/common";
import { toast } from "sonner";
import { Plus, X, Shield } from "lucide-react";

export default function Team() {
  const [users, setUsers] = useState(null);
  const [roles, setRoles] = useState({});
  const [brands, setBrands] = useState([]);
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState({ email: "", name: "", role: "operations", password: "", brand_access: [] });

  const load = () => api.get("/users").then((r) => setUsers(r.data)).catch(() => setUsers([]));
  useEffect(() => { load(); api.get("/roles").then((r) => setRoles(r.data)); api.get("/brands").then((r) => setBrands(r.data)); }, []);

  const create = async () => { try { await api.post("/users", form); toast.success("User added"); setShowNew(false); load(); } catch (e) { toast.error(formatApiError(e.response?.data?.detail)); } };

  if (!users) return <Loading />;
  return (
    <div>
      <PageHead overline="Access Control" title="Team & Access" desc="Role-based permissions enforced on backend queries, exports and jobs — not just navigation. Brand managers see only assigned brands."
        actions={<button data-testid="new-user-btn" onClick={() => setShowNew(true)} className="flex items-center gap-2 text-sm font-semibold text-white tnp-gradient px-3 py-2 rounded-lg"><Plus size={15} /> Add User</button>} />
      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-slate-500 text-xs uppercase tracking-wider"><tr><th className="text-left px-4 py-3">Name</th><th className="text-left px-4 py-3">Email</th><th className="text-left px-4 py-3">Role</th><th className="text-left px-4 py-3">Brand access</th></tr></thead>
          <tbody className="divide-y divide-slate-100">
            {users.map((u) => (
              <tr key={u.id} data-testid={`user-row-${u.id}`} className="hover:bg-slate-50">
                <td className="px-4 py-3 font-medium text-slate-800">{u.name}</td>
                <td className="px-4 py-3 text-slate-500">{u.email}</td>
                <td className="px-4 py-3"><span className="inline-flex items-center gap-1 text-xs font-semibold text-violet-700 bg-violet-50 px-2 py-1 rounded-full"><Shield size={11} />{roles[u.role] || u.role}</span></td>
                <td className="px-4 py-3 text-slate-500 text-xs">{u.brand_access?.length ? u.brand_access.join(", ") : "All authorized"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {showNew && (
        <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4" onClick={() => setShowNew(false)}>
          <div className="w-full max-w-md bg-white rounded-xl p-6 fade-in" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between mb-4"><h3 className="text-lg font-bold font-head">Add Team Member</h3><button onClick={() => setShowNew(false)}><X size={18} /></button></div>
            <div className="space-y-3 text-sm">
              <input data-testid="user-name-input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Name" className="w-full px-3 py-2 rounded-lg border border-slate-200" />
              <input data-testid="user-email-input" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} placeholder="Email" className="w-full px-3 py-2 rounded-lg border border-slate-200" />
              <input data-testid="user-password-input" type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} placeholder="Password" className="w-full px-3 py-2 rounded-lg border border-slate-200" />
              <select data-testid="user-role-select" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })} className="w-full px-3 py-2 rounded-lg border border-slate-200">{Object.entries(roles).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
              {form.role === "brand_manager" && (
                <div className="flex flex-wrap gap-1">{brands.map((b) => <button key={b.id} onClick={() => setForm({ ...form, brand_access: form.brand_access.includes(b.id) ? form.brand_access.filter((x) => x !== b.id) : [...form.brand_access, b.id] })} className={`px-2 py-1 rounded text-xs ${form.brand_access.includes(b.id) ? "bg-violet-600 text-white" : "bg-slate-100 text-slate-600"}`}>{b.name}</button>)}</div>
              )}
              <button data-testid="user-create-btn" onClick={create} className="w-full tnp-gradient text-white font-semibold py-2.5 rounded-lg">Create user</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
