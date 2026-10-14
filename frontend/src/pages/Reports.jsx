import React, { useEffect, useState } from "react";
import api, { rupees } from "@/lib/api";
import { useApp } from "@/context/AppContext";
import { PageHead, Loading, Pill, BrandDot } from "@/components/common";

const REPORTS = [
  { id: "registration", name: "Registration" },
  { id: "behaviour", name: "Customer Behaviour" },
  { id: "fund_transfer", name: "Fund Transfer" },
  { id: "upi_transfer", name: "UPI Transfer" },
  { id: "gaming", name: "Gaming" },
  { id: "feedback", name: "Feedback" },
  { id: "scheme", name: "Scheme Performance" },
];

export default function Reports() {
  const { selectedBrand } = useApp();
  const [active, setActive] = useState("registration");
  const [data, setData] = useState(null);

  useEffect(() => {
    setData(null);
    const b = selectedBrand === "ALL" ? "" : `?brand=${selectedBrand}`;
    api.get(`/reports/${active}${b}`).then((r) => setData(r.data));
  }, [active, selectedBrand]);

  return (
    <div>
      <PageHead overline="Analytics & Reports" title="Reports" desc="Built from stored operational records. Filters apply to every report. MRP × scans is not revenue; incremental uplift shown only with a valid baseline." />
      <div className="flex flex-wrap gap-2 mb-6">
        {REPORTS.map((r) => (
          <button key={r.id} data-testid={`report-tab-${r.id}`} onClick={() => setActive(r.id)}
            className={`px-3.5 py-2 rounded-lg text-sm font-semibold transition-colors ${active === r.id ? "tnp-gradient text-white" : "bg-white border border-slate-200 text-slate-600 hover:border-violet-300"}`}>{r.name}</button>
        ))}
      </div>
      {!data ? <Loading /> : (
        <div className="bg-white rounded-xl border border-slate-200 p-6">
          {active === "registration" && (
            <div>
              <div className="flex gap-6 mb-4"><div><div className="text-3xl font-bold text-violet-600 font-head">{data.group_customers}</div><div className="text-xs text-slate-400">Group customers</div></div><div><div className="text-3xl font-bold font-head">{data.consented}</div><div className="text-xs text-slate-400">Consented</div></div></div>
              <table className="w-full text-sm"><thead className="text-slate-400 text-xs uppercase"><tr><th className="text-left py-2">Brand</th><th className="text-right py-2">First participation</th></tr></thead><tbody>{data.by_brand.map((r) => <tr key={r.brand} className="border-t border-slate-100"><td className="py-2">{r.brand}</td><td className="py-2 text-right font-semibold">{r.customers}</td></tr>)}</tbody></table>
              <p className="text-xs text-slate-400 mt-3">{data.note}</p>
            </div>
          )}
          {active === "behaviour" && <div className="flex gap-8"><div><div className="text-3xl font-bold text-violet-600 font-head">{data.valid_scans}</div><div className="text-xs text-slate-400">Valid scans</div></div><div><div className="text-3xl font-bold font-head">{data.points_earned}</div><div className="text-xs text-slate-400">Points earned</div></div></div>}
          {(active === "fund_transfer" || active === "upi_transfer") && (
            <div>
              <p className="text-xs text-slate-400 mb-3">{data.note}</p>
              <table className="w-full text-sm"><thead className="text-slate-400 text-xs uppercase"><tr><th className="text-left py-2">Brand</th><th className="text-right py-2">Amount</th><th className="text-left py-2 pl-4">Status</th><th className="text-left py-2">UTR</th></tr></thead><tbody>{data.rows.map((r) => <tr key={r.id} className="border-t border-slate-100"><td className="py-2"><BrandDot id={r.brand_id} />{r.brand_id}</td><td className="py-2 text-right">{rupees(r.amount_paise)}</td><td className="py-2 pl-4"><Pill status={r.status}>{r.status}</Pill></td><td className="py-2 font-mono text-xs text-slate-500">{r.utr || "—"}</td></tr>)}</tbody></table>
            </div>
          )}
          {active === "gaming" && <div className="grid grid-cols-4 gap-4">{[["Plays", data.plays], ["Wins", data.wins], ["No-wins", data.no_wins], ["Prize points", data.prize_points]].map(([l, v]) => <div key={l} className="text-center bg-slate-50 rounded-lg p-4"><div className="text-2xl font-bold font-head">{v}</div><div className="text-xs text-slate-400">{l}</div></div>)}</div>}
          {active === "feedback" && <div><div className="text-3xl font-bold text-violet-600 font-head mb-3">{data.average} / 5 <span className="text-sm text-slate-400 font-normal">({data.responses} responses)</span></div>{[5, 4, 3, 2, 1].map((r) => <div key={r} className="text-sm text-slate-600 py-0.5">{r}★ — {data.distribution[r]}</div>)}</div>}
          {active === "scheme" && <table className="w-full text-sm"><thead className="text-slate-400 text-xs uppercase"><tr><th className="text-left py-2">Scheme</th><th className="text-right py-2">Budget used / total</th></tr></thead><tbody>{data.schemes.map((s, i) => <tr key={i} className="border-t border-slate-100"><td className="py-2">{s.name}</td><td className="py-2 text-right font-semibold">{s.used_budget_points} / {s.total_budget_points}</td></tr>)}</tbody></table>}
        </div>
      )}
      <div className="text-xs text-slate-400 mt-4">Export timestamp & filter context included in downloads · Powered by TagnPay</div>
    </div>
  );
}
