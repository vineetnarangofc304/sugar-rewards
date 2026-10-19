"""Pure, dependency-free computation for BrownSugar Doc points 2,3,4,5.

Imports ONLY the Python standard library. No DB client, no network, no app
singletons, no startup hooks. Endpoints fetch already-scoped raw docs and hand
them to these functions, so the logic is unit-testable fully offline.
"""
import csv
import io
from typing import Optional


class SkuValidationError(Exception):
    def __init__(self, status: int, message: str):
        self.status = status
        self.message = message
        super().__init__(message)


def mask_mobile(phone: Optional[str], masked: bool) -> Optional[str]:
    if masked and phone and len(phone) >= 5:
        return phone[:3] + "****" + phone[-2:]
    return phone


def earned_burned_balance(entries):
    """Uses existing ledger meanings: signed `points`. Earned = credits,
    burned = debits (absolute), balance = net sum (credits - burned)."""
    earned = sum(e["points"] for e in entries if e.get("points", 0) > 0)
    burned = -sum(e["points"] for e in entries if e.get("points", 0) < 0)
    balance = earned - burned
    return earned, burned, balance


def group_by(items, key):
    out = {}
    for it in items:
        out.setdefault(it.get(key), []).append(it)
    return out


# ---------------- Point 4: Registration report (customer-wise) ----------------
def build_registration_rows(customers, ledger_entries, masked):
    led = group_by(ledger_entries, "customer_id")
    rows = []
    for c in customers:
        e, b, bal = earned_burned_balance(led.get(c["id"], []))
        rows.append({
            "customer_id": c["id"],
            "name": c.get("name"),
            "mobile": mask_mobile(c.get("phone"), masked),
            "registration_brand": (c.get("brands") or [None])[0],
            "city": c.get("city"),
            "total_earned": e,
            "total_burned": b,
            "balance": bal,
            "registered_at": c.get("created_at"),
        })
    rows.sort(key=lambda r: r.get("registered_at") or "", reverse=True)
    return rows


# ---------------- Point 5a: Customer Behaviour (customer-wise) ----------------
def build_behaviour_rows(customers, claims, ledger_entries, plays, masked):
    claims_by = group_by(claims, "customer_id")
    led_by = group_by(ledger_entries, "customer_id")
    plays_by = group_by(plays, "customer_id")
    rows = []
    for c in customers:
        cid = c["id"]
        c_claims = claims_by.get(cid, [])
        earned = sum(x["points"] for x in led_by.get(cid, []) if x.get("points", 0) > 0)
        last = max([x.get("at", "") for x in c_claims] + [""])
        rows.append({
            "customer_id": cid,
            "name": c.get("name"),
            "mobile": mask_mobile(c.get("phone"), masked),
            "scans": len(c_claims),
            "points_earned": earned,
            "games_played": len(plays_by.get(cid, [])),
            "last_activity": last or None,
        })
    rows.sort(key=lambda r: r["scans"], reverse=True)
    return rows


# ---------------- Point 5b: Fund Transfer (customer-wise, not transfer actions) ----------------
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
        c = cust_by.get(cid, {})
        rows.append({
            "customer_id": cid,
            "name": c.get("name"),
            "mobile": mask_mobile(c.get("phone"), masked),
            "total_transferred_paise": a["succeeded_paise"],
            "succeeded": a["succeeded"],
            "processing": a["processing"],
            "failed": a["failed"],
            "total_requests": a["total_requests"],
        })
    rows.sort(key=lambda r: r["total_transferred_paise"], reverse=True)
    return rows


# ---------------- Point 2: Add SKU (schema + validation + dedupe) ----------------
def normalize_name(name: str) -> str:
    return " ".join((name or "").strip().upper().split())


def build_new_sku(body: dict, brand_ids, allowed_brands, existing_skus):
    """Returns a SKU doc ready to insert. Raises SkuValidationError on failure.
    `existing_skus` is the list of SKUs already in the target brand (for dedupe)."""
    brand_id = (body.get("brand_id") or "").strip()
    name = (body.get("name") or "").strip()
    if not brand_id or brand_id not in brand_ids:
        raise SkuValidationError(400, "Valid brand_id is required")
    if allowed_brands is not None and brand_id not in allowed_brands:
        raise SkuValidationError(403, "You are not authorized for this brand")
    if not name:
        raise SkuValidationError(400, "SKU name is required")
    rp = body.get("reward_points")
    if rp is not None and (not isinstance(rp, int) or rp < 0):
        raise SkuValidationError(400, "Reward points must be a non-negative integer")
    norm = normalize_name(name)
    stable_key = f"MANUAL::{brand_id}::{norm}"
    for s in existing_skus:
        if s.get("stable_key") == stable_key or normalize_name(s.get("name", "")) == norm:
            raise SkuValidationError(409, f"A SKU with this name already exists for {brand_id}")
    mrp = body.get("mrp_rupees")
    category = (body.get("category") or "").strip() or None
    return {
        "brand_id": brand_id,
        "sheet": "MANUAL",
        "source_row": None,
        "stable_key": stable_key,
        "fingerprint": stable_key,
        "import_batch_id": None,
        "source_code": None,
        "proposed_code": None,
        "display_code": (body.get("display_code") or norm[:16].replace(" ", "-")),
        "code_status": "manual",
        "name_raw": name,
        "name": name,
        "category_raw": category,
        "category": category,
        "category_needs_review": category is None,
        "reward_points": rp,
        "mrp_paise": int(round(float(mrp) * 100)) if mrp not in (None, "") else None,
        "status": "draft",
    }


# ---------------- Point 3: QR batch CSV export (no generation) ----------------
def tokens_to_csv(batch: dict, tokens) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["token", "batch_id", "brand_id", "sku_name", "base_reward_points", "status", "claimed_at"])
    for t in tokens:
        w.writerow([
            t.get("token"),
            t.get("batch_id"),
            t.get("brand_id"),
            batch.get("sku_name", ""),
            t.get("base_reward_points"),
            t.get("status"),
            t.get("claimed_at", ""),
        ])
    return buf.getvalue()
