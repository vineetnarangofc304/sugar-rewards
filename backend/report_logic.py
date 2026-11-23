"""Pure, stdlib-only computation for BrownSugar Doc points 1-5 (unit-testable offline)."""
import csv
import io
import math
import re
from typing import Optional

# Ledger types that represent points ISSUED to a customer (redeem_release is a reversal, not issuance).
ISSUANCE_TYPES = ("earn_scan", "scheme_bonus", "game_win", "adjust")
REGISTRATION_BRAND_STATUS = "pending_definition"
MAX_MRP_RUPEES = 10_000_000
MAX_REWARD_POINTS = 100_000
CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9\-_]{1,31}$")


class SkuValidationError(Exception):
    def __init__(self, status: int, message: str):
        self.status = status
        self.message = message
        super().__init__(message)


def mask_mobile(phone: Optional[str], masked: bool) -> Optional[str]:
    if masked and phone and len(phone) >= 5:
        prefix = phone[:3] if phone.startswith("+") else ""
        return prefix + "****" + phone[-2:]
    return phone


def earned_burned_balance(entries):
    """Signed ledger; a redeem_release reverses its reserve, so it reduces burn instead of adding to earn."""
    released = sum(e["points"] for e in entries if e.get("type") == "redeem_release" and e.get("points", 0) > 0)
    earned = sum(e["points"] for e in entries if e.get("points", 0) > 0 and e.get("type") != "redeem_release")
    burned = -sum(e["points"] for e in entries if e.get("points", 0) < 0) - released
    return earned, burned, earned - burned


def group_by(items, key):
    out = {}
    for it in items:
        out.setdefault(it.get(key), []).append(it)
    return out


def is_issuance(e) -> bool:
    return e.get("type") in ISSUANCE_TYPES and e.get("points", 0) > 0


def _ident(c, masked):
    return {"customer_id": c.get("id"), "name": c.get("name"), "mobile": mask_mobile(c.get("phone"), masked)}


# ---------------- Point 4: Registration ----------------
def build_registration_rows(customers, ledger_entries, masked):
    led = group_by(ledger_entries, "customer_id")
    rows = []
    for c in customers:
        e, b, bal = earned_burned_balance(led.get(c["id"], []))
        rows.append({
            **_ident(c, masked),
            "registration_brand": None,
            "registration_brand_status": REGISTRATION_BRAND_STATUS,
            "brands_joined": list(c.get("brands") or []),
            "city": c.get("city"),
            "state": c.get("state"),
            "total_earned": e,
            "total_burned": b,
            "balance": bal,
            "registered_at": c.get("created_at"),
        })
    rows.sort(key=lambda r: r.get("registered_at") or "", reverse=True)
    return rows


# ---------------- Point 1: Points Issued (customer-wise) ----------------
def build_points_issued_rows(customers, ledger_entries, masked):
    cust_by = {c["id"]: c for c in customers}
    agg = {}
    for e in ledger_entries:
        if not is_issuance(e):
            continue
        a = agg.setdefault(e["customer_id"], {"scan_points": 0, "scheme_bonus_points": 0, "game_points": 0,
                                               "adjustment_points": 0, "entries": 0, "brands": set(), "last": ""})
        key = {"earn_scan": "scan_points", "scheme_bonus": "scheme_bonus_points",
               "game_win": "game_points", "adjust": "adjustment_points"}[e["type"]]
        a[key] += e["points"]
        a["entries"] += 1
        a["brands"].add(e.get("brand_id"))
        a["last"] = max(a["last"], e.get("at") or "")
    rows = []
    for cid, a in agg.items():
        rows.append({
            **_ident(cust_by.get(cid, {"id": cid}), masked),
            "customer_id": cid,
            "brands": sorted(b for b in a["brands"] if b),
            "scan_points": a["scan_points"],
            "scheme_bonus_points": a["scheme_bonus_points"],
            "game_points": a["game_points"],
            "adjustment_points": a["adjustment_points"],
            "total_issued": a["scan_points"] + a["scheme_bonus_points"] + a["game_points"] + a["adjustment_points"],
            "credit_entries": a["entries"],
            "last_issued_at": a["last"] or None,
        })
    rows.sort(key=lambda r: r["total_issued"], reverse=True)
    return rows


# ---------------- Point 5: Customer Behaviour ----------------
def build_behaviour_rows(customers, claims, ledger_entries, plays, masked):
    claims_by = group_by(claims, "customer_id")
    led_by = group_by(ledger_entries, "customer_id")
    plays_by = group_by(plays, "customer_id")
    rows = []
    for c in customers:
        cid = c["id"]
        c_claims = claims_by.get(cid, [])
        earned = sum(x["points"] for x in led_by.get(cid, []) if x.get("points", 0) > 0 and x.get("type") != "redeem_release")
        last = max([x.get("at", "") for x in c_claims] + [""])
        rows.append({
            **_ident(c, masked),
            "scans": len(c_claims),
            "points_earned": earned,
            "games_played": len(plays_by.get(cid, [])),
            "last_activity": last or None,
        })
    rows.sort(key=lambda r: r["scans"], reverse=True)
    return rows


# ---------------- Point 5: Fund Transfer ----------------
def build_fund_transfer_rows(customers, payouts, masked):
    cust_by = {c["id"]: c for c in customers}
    agg = {}
    for p in payouts:
        cid = p.get("customer_id")
        a = agg.setdefault(cid, {"succeeded_paise": 0, "succeeded": 0, "processing": 0, "failed": 0, "total_requests": 0})
        a["total_requests"] += 1
        st = p.get("status")
        if st == "succeeded":
            a["succeeded_paise"] += p.get("amount_paise", 0)
            a["succeeded"] += 1
        elif st in ("processing", "queued", "unknown"):
            a["processing"] += 1
        elif st in ("failed", "reversed"):
            a["failed"] += 1
    rows = []
    for cid, a in agg.items():
        rows.append({
            **_ident(cust_by.get(cid, {"id": cid}), masked),
            "customer_id": cid,
            "total_transferred_paise": a["succeeded_paise"],
            "succeeded": a["succeeded"],
            "processing": a["processing"],
            "failed": a["failed"],
            "total_requests": a["total_requests"],
        })
    rows.sort(key=lambda r: r["total_transferred_paise"], reverse=True)
    return rows


# ---------------- Point 5: UPI Transfer (transaction rows + customer identity) ----------------
def build_upi_rows(customers, payouts, masked):
    cust_by = {c["id"]: c for c in customers}
    rows = []
    for p in payouts:
        c = cust_by.get(p.get("customer_id"), {"id": p.get("customer_id")})
        rows.append({
            **_ident(c, masked),
            "customer_id": p.get("customer_id"),
            "payout_id": p.get("id"),
            "brand_id": p.get("brand_id"),
            "amount_paise": p.get("amount_paise", 0),
            "status": p.get("status"),
            "utr": p.get("utr"),
            "created_at": p.get("created_at"),
        })
    return rows


# ---------------- Point 5: Gaming ----------------
def build_gaming_rows(customers, plays, masked):
    cust_by = {c["id"]: c for c in customers}
    rows = []
    for cid, ps in group_by(plays, "customer_id").items():
        wins = [p for p in ps if p.get("won")]
        rows.append({
            **_ident(cust_by.get(cid, {"id": cid}), masked),
            "customer_id": cid,
            "plays": len(ps),
            "wins": len(wins),
            "no_wins": len(ps) - len(wins),
            "prize_points": sum(p.get("prize_points", 0) for p in wins),
            "last_played_at": max(p.get("at", "") for p in ps) or None,
        })
    rows.sort(key=lambda r: r["plays"], reverse=True)
    return rows


# ---------------- Point 5: Feedback ----------------
def build_feedback_rows(customers, responses, masked):
    cust_by = {c["id"]: c for c in customers}
    rows = []
    for cid, rs in group_by(responses, "customer_id").items():
        ratings = [r["rating"] for r in rs if r.get("rating")]
        latest = max(rs, key=lambda r: r.get("at", ""))
        rows.append({
            **_ident(cust_by.get(cid, {"id": cid}), masked),
            "customer_id": cid,
            "responses": len(rs),
            "average_rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
            "latest_rating": latest.get("rating"),
            "latest_comment": latest.get("comment") or "",
            "last_feedback_at": latest.get("at"),
        })
    rows.sort(key=lambda r: r.get("last_feedback_at") or "", reverse=True)
    return rows


# ---------------- Point 5: Scheme ----------------
def build_scheme_customer_rows(customers, bonus_entries, scheme_names, masked):
    cust_by = {c["id"]: c for c in customers}
    rows = []
    for cid, es in group_by(bonus_entries, "customer_id").items():
        rows.append({
            **_ident(cust_by.get(cid, {"id": cid}), masked),
            "customer_id": cid,
            "schemes": sorted({scheme_names.get(e.get("ref_id"), "Unlinked scheme reference") for e in es}),
            "bonus_awards": len(es),
            "bonus_points": sum(e.get("points", 0) for e in es),
            "last_bonus_at": max(e.get("at", "") for e in es) or None,
        })
    rows.sort(key=lambda r: r["bonus_points"], reverse=True)
    return rows


# ---------------- Point 2: Add SKU ----------------
def normalize_name(name: str) -> str:
    return " ".join((name or "").strip().upper().split())


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def build_new_sku(body: dict, brand_ids, allowed_brands, existing_skus):
    """Validate + dedupe a new SKU against `existing_skus` of the same brand. Raises SkuValidationError."""
    brand_id = (body.get("brand_id") or "").strip()
    name = " ".join((body.get("name") or "").split())
    if not brand_id or brand_id not in brand_ids:
        raise SkuValidationError(400, "Valid brand is required")
    if allowed_brands is not None and brand_id not in allowed_brands:
        raise SkuValidationError(403, "You are not authorized for this brand")
    if len(name) < 2 or len(name) > 200:
        raise SkuValidationError(400, "SKU name must be 2-200 characters")
    rp = body.get("reward_points")
    if rp is not None and (not _is_int(rp) or rp < 0 or rp > MAX_REWARD_POINTS):
        raise SkuValidationError(400, f"Reward points must be a whole number between 0 and {MAX_REWARD_POINTS}")
    mrp = body.get("mrp_rupees")
    if mrp is not None:
        if isinstance(mrp, bool) or not isinstance(mrp, (int, float)) or not math.isfinite(mrp):
            raise SkuValidationError(400, "MRP must be a number")
        if mrp < 0:
            raise SkuValidationError(400, "MRP cannot be negative")
        if mrp > MAX_MRP_RUPEES:
            raise SkuValidationError(400, "MRP is too large")
        if round(mrp * 100) != round(mrp * 100, 6):
            raise SkuValidationError(400, "MRP can have at most 2 decimal places")
    norm = normalize_name(name)
    stable_key = f"MANUAL::{brand_id}::{norm}"
    for s in existing_skus:
        if s.get("stable_key") == stable_key or normalize_name(s.get("name", "")) == norm:
            raise SkuValidationError(409, f"A SKU named '{name}' already exists for this brand")
    codes = {(s.get("display_code") or "").upper() for s in existing_skus}
    raw_code = (body.get("display_code") or "").strip().upper()
    if raw_code:
        if not CODE_RE.match(raw_code):
            raise SkuValidationError(400, "SKU code must be 2-32 chars: letters, digits, '-' or '_'")
        if raw_code in codes:
            raise SkuValidationError(409, f"SKU code '{raw_code}' is already used in this brand")
        code = raw_code
    else:
        base = re.sub(r"[^A-Z0-9]+", "-", norm).strip("-")[:16].strip("-") or "SKU"
        code, n = base, 2
        while code in codes:
            code = f"{base}-{n}"
            n += 1
    category = " ".join((body.get("category") or "").split()) or None
    return {
        "brand_id": brand_id, "sheet": "MANUAL", "source_row": None,
        "stable_key": stable_key, "fingerprint": stable_key, "import_batch_id": None,
        "source_code": None, "proposed_code": None, "display_code": code, "code_status": "manual",
        "name_raw": name, "name": name, "category_raw": category, "category": category,
        "category_needs_review": category is None, "reward_points": rp,
        "mrp_paise": int(round(mrp * 100)) if mrp is not None else None,
        "status": "draft",
    }


# ---------------- Point 3: QR batch CSV export ----------------
def csv_safe(v):
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


QR_CSV_HEADER = ["serial_no", "qr_payload", "claim_message", "batch_id", "brand_id", "sku_code", "sku_name",
                 "base_reward_points", "status", "claimed_at", "token"]


def qr_payload(token: str, wa_number: str = "") -> str:
    """What the printed QR encodes: a WhatsApp click-to-chat link when a bot number is set, else the raw token."""
    return f"https://wa.me/{wa_number}?text=CLAIM%20{token}" if wa_number else token


def tokens_to_csv(batch: dict, tokens, sku_code: str = "", wa_number: str = "") -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(QR_CSV_HEADER)
    for i, t in enumerate(tokens, 1):
        w.writerow([i, qr_payload(t.get("token"), wa_number), f"CLAIM {t.get('token')}", t.get("batch_id"), t.get("brand_id"),
                    csv_safe(sku_code), csv_safe(batch.get("sku_name", "")), t.get("base_reward_points"),
                    t.get("status"), t.get("claimed_at") or "", t.get("token")])
    return buf.getvalue()
