import React, { useState } from "react";
import { ChevronDown, Gift, Package, Ticket } from "lucide-react";

const ORDER = { placed: "Order placed", dispatched: "On the way", delivered: "Delivered", cancelled: "Cancelled" };
const COUPON = { issued: "Active", used: "Used", expired: "Expired" };
const day = (d) => (d ? new Date(d).toLocaleDateString([], { day: "numeric", month: "short" }) : "");

const Row = ({ icon: Icon, label, value, sub, tid }) => (
  <div data-testid={tid} className="flex items-center gap-2.5 min-w-0">
    <div className="w-8 h-8 rounded-full bg-[#e7f8f1] text-[#008069] flex items-center justify-center shrink-0"><Icon size={15} /></div>
    <div className="min-w-0">
      <div className="text-[11px] uppercase tracking-wide text-[#667781]">{label}</div>
      <div className="text-[14px] font-semibold text-[#111b21] truncate">{value}</div>
      {sub && <div className="text-[11.5px] text-[#667781] truncate">{sub}</div>}
    </div>
  </div>
);

export const HomeCard = ({ s }) => {
  const [open, setOpen] = useState(true);
  if (!s) return null;
  const c = s.coupon, o = s.order;
  return (
    <div data-testid="club-home-card" className="mx-3 sm:mx-[8%] mt-2 rounded-xl bg-white/95 backdrop-blur shadow-[0_2px_10px_rgba(11,20,26,.12)] club-pop">
      <button data-testid="club-home-card-toggle" onClick={() => setOpen(!open)} className="w-full flex items-center justify-between px-3.5 py-2.5">
        <span className="flex items-baseline gap-2">
          <span data-testid="club-home-balance" className="text-[22px] font-bold text-[#008069] leading-none">{s.balance}</span>
          <span className="text-[12.5px] text-[#54656f]">points · worth ₹{s.worth}</span>
        </span>
        <ChevronDown size={18} className={`text-[#667781] transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div className="grid grid-cols-2 gap-3 px-3.5 pb-3 pt-0.5 border-t border-[#f0f2f5]">
          <div className="pt-2.5">{c ? <Row tid="club-home-coupon" icon={Ticket} label="Latest coupon" value={c.code} sub={`${COUPON[c.status] || c.status} · till ${day(c.expires_at)}`} />
            : <Row tid="club-home-coupon" icon={Gift} label="Latest coupon" value="None yet" sub="Scan a QR to get one" />}</div>
          <div className="pt-2.5">{o ? <Row tid="club-home-order" icon={Package} label={`Order ${o.order_no}`} value={ORDER[o.status] || o.status} sub={o.product_name} />
            : <Row tid="club-home-order" icon={Package} label="Orders" value="No orders yet" sub="Redeem points for products" />}</div>
        </div>
      )}
    </div>
  );
};
