"""QR + claim engine, ledger/passbook, customers, schemes, games, feedback."""
import asyncio
import io
import zipfile
import segno
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
import report_logic as RL
from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime
from core import (db, get_current_user, require_roles, scope_filter, user_brand_ids,
                  clean, gen_id, iso, now_utc, audit, IST)

router = APIRouter()


# ---------------- Ledger helpers ----------------
async def brand_balances(customer_id: str) -> dict:
    pipeline = [{"$match": {"customer_id": customer_id}},
                {"$group": {"_id": "$brand_id", "pts": {"$sum": "$points"}}}]
    out = {}
    async for r in db.ledger_entries.aggregate(pipeline):
        out[r["_id"]] = r["pts"]
    return out


async def post_ledger(customer_id, brand_id, ltype, points, ref_type, ref_id, reason, demo=False, sku_id=None):
    await db.ledger_entries.insert_one({
        "id": gen_id(), "customer_id": customer_id, "brand_id": brand_id, "type": ltype,
        "points": points, "ref_type": ref_type, "ref_id": ref_id, "reason": reason,
        "sku_id": sku_id, "demo": demo, "at": iso()})


async def evaluate_schemes(brand_id, sku, base_points, customer):
    """Return (bonus_points, applied_scheme, breakdown). Highest-priority eligible wins (no stacking by default)."""
    now = now_utc().astimezone(IST)
    day = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][now.weekday()]
    schemes = await db.schemes.find({"brand_id": brand_id, "enabled": True}).sort("priority", -1).to_list(100)
    eligible = []
    for s in schemes:
        c = s.get("conditions", {})
        if c.get("days") and day not in c["days"]:
            continue
        if c.get("categories") and (sku.get("category") not in c["categories"]):
            continue
        if c.get("states"):
            if not customer.get("state"):
                continue
            if customer["state"] not in c["states"]:
                continue
        # budget check
        if s.get("total_budget_points") and s.get("used_budget_points", 0) >= s["total_budget_points"]:
            continue
        eligible.append(s)
    if not eligible:
        return 0, None, {"applied": None, "reason": "No eligible scheme"}
    win = eligible[0]
    if win["bonus_type"] == "multiplier":
        bonus = int(round(base_points * (win.get("multiplier", 1.0) - 1.0)))
    else:
        bonus = int(win.get("bonus_points", 0))
    breakdown = {"applied": win["name"], "type": win["bonus_type"],
                 "others_skipped": [e["name"] for e in eligible[1:]]}
    await db.schemes.update_one({"id": win["id"]}, {"$inc": {"used_budget_points": bonus}})
    return bonus, win, breakdown


# ---------------- QR management ----------------
class QRBatchCreate(BaseModel):
    brand_id: str
    sku_id: str
    quantity: int
    base_reward_points: int


@router.get("/qr/batches")
async def qr_batches(user: dict = Depends(get_current_user), brand: Optional[str] = None):
    f = scope_filter(user, brand)
    rows = await db.qr_batches.find(f).sort("created_at", -1).to_list(200)
    return [clean(r) for r in rows]


@router.post("/qr/batches")
async def create_qr_batch(body: QRBatchCreate,
                          user: dict = Depends(require_roles("super_admin", "group_admin", "brand_manager", "operations"))):
    allowed = user_brand_ids(user)
    if allowed is not None and body.brand_id not in allowed:
        raise HTTPException(403, "Not authorized for this brand")
    sku = await db.skus.find_one({"id": body.sku_id})
    if not sku or sku["brand_id"] != body.brand_id:
        raise HTTPException(400, "Invalid SKU for selected brand")
    if body.base_reward_points <= 0:
        raise HTTPException(400, "Base reward points must be greater than zero")
    if body.quantity < 1 or body.quantity > 5000:
        raise HTTPException(400, "Quantity must be between 1 and 5000")
    batch = {"id": gen_id(), "brand_id": body.brand_id, "sku_id": body.sku_id, "sku_name": sku["name"],
             "quantity": body.quantity, "base_reward_points": body.base_reward_points, "reward_version": 1,
             "status": "draft", "generated": body.quantity, "claimed": 0, "demo": False, "created_at": iso()}
    await db.qr_batches.insert_one(batch)
    tokens = [{"id": gen_id(), "batch_id": batch["id"], "brand_id": body.brand_id, "sku_id": body.sku_id,
               "token": "QR-" + gen_id().replace("-", "")[:18], "base_reward_points": body.base_reward_points,
               "status": "inactive", "demo": False, "created_at": iso()} for _ in range(body.quantity)]
    await db.qr_tokens.insert_many(tokens)
    await audit(user, "qr.batch.create", "qr_batch", batch["id"], {"qty": body.quantity})
    est_liability_paise = body.quantity * body.base_reward_points * 25
    return {**clean(batch), "estimated_base_liability_paise": est_liability_paise}


@router.post("/qr/batches/{batch_id}/activate")
async def activate_batch(batch_id: str,
                         user: dict = Depends(require_roles("super_admin", "group_admin", "brand_manager", "operations"))):
    batch = await db.qr_batches.find_one({"id": batch_id})
    if not batch:
        raise HTTPException(404, "Batch not found")
    await db.qr_batches.update_one({"id": batch_id}, {"$set": {"status": "active"}})
    await db.qr_tokens.update_many({"batch_id": batch_id, "status": "inactive"}, {"$set": {"status": "active"}})
    await audit(user, "qr.batch.activate", "qr_batch", batch_id)
    return {"ok": True}


@router.get("/qr/batches/{batch_id}/tokens")
async def batch_tokens(batch_id: str, user: dict = Depends(get_current_user)):
    rows = await db.qr_tokens.find({"batch_id": batch_id}).limit(100).to_list(100)
    return [clean(r) for r in rows]


async def _export_tokens(batch_id: str, user: dict):
    batch = await db.qr_batches.find_one({"id": batch_id})
    if not batch:
        raise HTTPException(404, "Batch not found")
    allowed = user_brand_ids(user)
    if allowed is not None and batch["brand_id"] not in allowed:
        raise HTTPException(403, "You are not authorized for this brand")
    tokens = await db.qr_tokens.find({"batch_id": batch_id}).sort([("created_at", 1), ("_id", 1)]).to_list(None)
    expected = batch.get("quantity", 0)
    if len(tokens) != expected:
        raise HTTPException(409, f"Export integrity check failed: batch has {expected} units but {len(tokens)} codes were found. Nothing was exported.")
    sku = await db.skus.find_one({"id": batch.get("sku_id")}) or {}
    wa = await db.settings.find_one({"id": "wa_bot"}) or {}
    return batch, tokens, sku.get("display_code", ""), wa.get("sender_number", "")


def _count_headers(n, expected, filename):
    return {"Content-Disposition": f'attachment; filename="{filename}"',
            "X-Row-Count": str(n), "X-Expected-Count": str(expected),
            "Access-Control-Expose-Headers": "X-Row-Count, X-Expected-Count, Content-Disposition"}


@router.get("/qr/batches/{batch_id}/export")
async def export_batch(batch_id: str, user: dict = Depends(get_current_user)):
    """Download an ALREADY-generated batch as printer-usable CSV. Issues/generates nothing."""
    batch, tokens, sku_code, wa = await _export_tokens(batch_id, user)
    csv_text = "\ufeff" + RL.tokens_to_csv(batch, tokens, sku_code, wa)
    await audit(user, "qr.batch.export", "qr_batch", batch_id, {"rows": len(tokens), "format": "csv"})
    return Response(content=csv_text, media_type="text/csv; charset=utf-8",
                    headers=_count_headers(len(tokens), batch["quantity"], f"qr_batch_{batch_id}.csv"))


def _build_qr_zip(batch, tokens, sku_code, wa="") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        width = len(str(len(tokens)))
        for i, t in enumerate(tokens, 1):
            img = io.BytesIO()
            segno.make(RL.qr_payload(t["token"], wa), error="m").save(img, kind="png", scale=10, border=4)
            z.writestr(f"{str(i).zfill(width)}_{t['token']}.png", img.getvalue())
        z.writestr("manifest.csv", "\ufeff" + RL.tokens_to_csv(batch, tokens, sku_code, wa))
    return buf.getvalue()


@router.get("/qr/batches/{batch_id}/export-images")
async def export_batch_images(batch_id: str, user: dict = Depends(get_current_user)):
    """ZIP of one PNG QR image per EXISTING code + manifest.csv. Issues/generates no new codes."""
    batch, tokens, sku_code, wa = await _export_tokens(batch_id, user)
    data = await asyncio.to_thread(_build_qr_zip, batch, tokens, sku_code, wa)
    await audit(user, "qr.batch.export", "qr_batch", batch_id, {"rows": len(tokens), "format": "png_zip"})
    return Response(content=data, media_type="application/zip",
                    headers=_count_headers(len(tokens), batch["quantity"], f"qr_batch_{batch_id}_images.zip"))


@router.get("/qr/resolve/{token}")
async def resolve_token(token: str):
    """Link preview / handoff. NEVER consumes the code or awards points."""
    t = await db.qr_tokens.find_one({"token": token})
    if not t:
        raise HTTPException(404, "This code is not recognized")
    brand = await db.brands.find_one({"id": t["brand_id"]})
    sku = await db.skus.find_one({"id": t["sku_id"]})
    settings = await db.settings.find_one({"id": "program"})
    return {"brand": clean(brand), "sku_name": sku["name"] if sku else "", "status": t["status"],
            "whatsapp_number": settings.get("whatsapp_number"),
            "claim_ref": token, "note": "Opening this link awards nothing. Send the prefilled WhatsApp message to claim."}


class ClaimBody(BaseModel):
    token: str
    phone: str
    name: Optional[str] = None
    language: Optional[str] = "en"
    city: Optional[str] = None
    state: Optional[str] = None


@router.post("/qr/claim")
async def claim(body: ClaimBody):
    """Atomic single-winner claim: one credit per token."""
    t = await db.qr_tokens.find_one({"token": body.token})
    if not t:
        await db.scan_attempts.insert_one({"id": gen_id(), "token": body.token, "result": "not_found", "at": iso()})
        raise HTTPException(404, "Invalid code")
    if t["status"] in ("expired", "revoked", "inactive"):
        raise HTTPException(400, f"This code is {t['status']} and cannot be claimed")

    # resolve/register customer by phone (one identity per program)
    customer = await db.customers.find_one({"phone": body.phone})
    if not customer:
        customer = {"id": gen_id(), "name": body.name or "Guest", "phone": body.phone,
                    "wa_id": gen_id()[:15], "language": body.language or "en",
                    "city": body.city, "state": body.state, "consent": True, "marketing_opt_in": False,
                    "demo": t.get("demo", False), "brands": [t["brand_id"]], "created_at": iso()}
        await db.customers.insert_one(customer)
    else:
        if t["brand_id"] not in customer.get("brands", []):
            await db.customers.update_one({"id": customer["id"]}, {"$addToSet": {"brands": t["brand_id"]}})

    # atomic claim
    receipt = await credit_token(t, customer)
    if receipt is None:
        # already claimed
        if t.get("claimed_by") == customer["id"]:
            existing = await db.qr_claims.find_one({"token": body.token, "customer_id": customer["id"]})
            return {"already_claimed": True, "own": True, "receipt": clean(existing) if existing else None,
                    "message": "You already claimed this code. Here is your original receipt."}
        raise HTTPException(409, "This code has already been claimed by another customer")
    # offer game eligibility
    game = await db.games.find_one({"$or": [{"brand_id": t["brand_id"]}, {"brand_id": "ALL"}], "enabled": True})
    return {"ok": True, "customer_id": customer["id"], "receipt": clean(receipt),
            "game_available": clean(game) if game else None}


async def credit_token(t: dict, customer: dict):
    """Atomic single-winner credit of an active token. Returns receipt, or None if the token was not active."""
    updated = await db.qr_tokens.find_one_and_update(
        {"token": t["token"], "status": "active"},
        {"$set": {"status": "claimed", "claimed_by": customer["id"], "claimed_at": iso()}})
    if not updated:
        return None
    sku = await db.skus.find_one({"id": t["sku_id"]})
    base = t["base_reward_points"]
    await post_ledger(customer["id"], t["brand_id"], "earn_scan", base, "qr_claim", t["id"],
                      f"Scan: {sku['name']}", demo=t.get("demo", False), sku_id=sku["id"])
    bonus, applied, breakdown = await evaluate_schemes(t["brand_id"], sku, base, customer)
    if bonus:
        await post_ledger(customer["id"], t["brand_id"], "scheme_bonus", bonus, "scheme",
                          applied["id"], f"Scheme: {applied['name']}", demo=t.get("demo", False))
    await db.qr_batches.update_one({"id": t["batch_id"]}, {"$inc": {"claimed": 1}})
    balances = await brand_balances(customer["id"])
    receipt = {"id": gen_id(), "token": t["token"], "customer_id": customer["id"], "brand_id": t["brand_id"],
               "sku_name": sku["name"], "base_points": base, "bonus_points": bonus, "total_points": base + bonus,
               "scheme": breakdown, "balance": balances.get(t["brand_id"], 0),
               "demo": t.get("demo", False), "at": iso()}
    await db.qr_claims.insert_one(dict(receipt))
    return receipt


# ---------------- Customers / passbook ----------------
@router.get("/customers")
async def list_customers(user: dict = Depends(get_current_user), brand: Optional[str] = None,
                         search: Optional[str] = None, page: int = 1, page_size: int = 25):
    f = {}
    allowed = user_brand_ids(user)
    bf = scope_filter(user, brand)
    if "brand_id" in bf:
        f["brands"] = bf["brand_id"] if isinstance(bf["brand_id"], str) else bf["brand_id"]
    if search:
        f["$or"] = [{"name": {"$regex": search, "$options": "i"}}, {"phone": {"$regex": search, "$options": "i"}}]
    total = await db.customers.count_documents(f)
    rows = await db.customers.find(f).sort("created_at", -1).skip((page - 1) * page_size).limit(page_size).to_list(page_size)
    out = []
    masked = user.get("role") == "support"
    for c in rows:
        c = clean(c)
        bal = await brand_balances(c["id"])
        c["balances"] = bal
        c["total_points"] = sum(bal.values())
        if masked:
            c["phone"] = c["phone"][:3] + "****" + c["phone"][-2:]
        out.append(c)
    return {"total": total, "items": out, "page": page}


@router.get("/customers/{cid}")
async def customer_detail(cid: str, user: dict = Depends(get_current_user)):
    c = await db.customers.find_one({"id": cid})
    if not c:
        raise HTTPException(404, "Customer not found")
    c = clean(c)
    ledger = await db.ledger_entries.find({"customer_id": cid}).sort("at", -1).to_list(500)
    bal = await brand_balances(cid)
    if user.get("role") == "support":
        c["phone"] = c["phone"][:3] + "****" + c["phone"][-2:]
    return {"customer": c, "balances": bal, "total_points": sum(bal.values()),
            "ledger": [clean(l) for l in ledger]}


class AdjustBody(BaseModel):
    brand_id: str
    points: int
    reason: str


@router.post("/customers/{cid}/adjust")
async def adjust_points(cid: str, body: AdjustBody,
                        user: dict = Depends(require_roles("super_admin", "group_admin", "finance"))):
    if not body.reason.strip():
        raise HTTPException(400, "A reason is required for manual adjustments")
    c = await db.customers.find_one({"id": cid})
    if not c:
        raise HTTPException(404, "Customer not found")
    await post_ledger(cid, body.brand_id, "adjust", body.points, "manual", gen_id(),
                      f"Manual adjustment by {user['email']}: {body.reason}", demo=c.get("demo", False))
    await audit(user, "customer.adjust", "customer", cid, {"points": body.points, "reason": body.reason})
    return {"ok": True, "balances": await brand_balances(cid)}


# ---------------- Schemes ----------------
class SchemeBody(BaseModel):
    name: str
    brand_id: str
    bonus_type: str = "additive"
    bonus_points: int = 0
    multiplier: float = 1.0
    conditions: dict = {}
    priority: int = 10
    enabled: bool = True
    per_customer_cap: int = 0
    total_budget_points: int = 0


@router.get("/schemes")
async def list_schemes(user: dict = Depends(get_current_user), brand: Optional[str] = None):
    f = scope_filter(user, brand)
    rows = await db.schemes.find(f).sort("priority", -1).to_list(200)
    return [clean(r) for r in rows]


@router.post("/schemes")
async def create_scheme(body: SchemeBody,
                        user: dict = Depends(require_roles("super_admin", "group_admin", "brand_manager"))):
    doc = {**body.model_dump(), "id": gen_id(), "used_budget_points": 0, "demo": False, "created_at": iso()}
    await db.schemes.insert_one(doc)
    await audit(user, "scheme.create", "scheme", doc["id"])
    return clean(doc)


@router.patch("/schemes/{sid}")
async def update_scheme(sid: str, body: dict,
                        user: dict = Depends(require_roles("super_admin", "group_admin", "brand_manager"))):
    body.pop("id", None)
    body["updated_at"] = iso()
    await db.schemes.update_one({"id": sid}, {"$set": body})
    return clean(await db.schemes.find_one({"id": sid}))


class SimulateBody(BaseModel):
    brand_id: str
    category: Optional[str] = None
    base_points: int = 20
    state: Optional[str] = None
    day: Optional[str] = None


@router.post("/schemes/simulate")
async def simulate_scheme(body: SimulateBody, user: dict = Depends(get_current_user)):
    fake_sku = {"category": body.category}
    fake_cust = {"state": body.state}
    schemes = await db.schemes.find({"brand_id": body.brand_id, "enabled": True}).sort("priority", -1).to_list(100)
    eligible = []
    for s in schemes:
        c = s.get("conditions", {})
        if c.get("days") and body.day and body.day not in c["days"]:
            continue
        if c.get("categories") and body.category not in c["categories"]:
            continue
        if c.get("states") and (not body.state or body.state not in c["states"]):
            continue
        eligible.append(s)
    if not eligible:
        return {"base": body.base_points, "bonus": 0, "total": body.base_points, "applied": None,
                "reason": "No eligible scheme for these inputs"}
    win = eligible[0]
    bonus = int(round(body.base_points * (win["multiplier"] - 1))) if win["bonus_type"] == "multiplier" else win["bonus_points"]
    return {"base": body.base_points, "bonus": bonus, "total": body.base_points + bonus,
            "applied": win["name"], "priority": win["priority"],
            "skipped": [e["name"] for e in eligible[1:]]}


# ---------------- Games ----------------
@router.get("/games")
async def list_games(user: dict = Depends(get_current_user), brand: Optional[str] = None):
    f = scope_filter(user, brand) if brand else {}
    rows = await db.games.find(f).to_list(100)
    return [clean(r) for r in rows]


@router.post("/games")
async def create_game(body: dict, user: dict = Depends(require_roles("super_admin", "group_admin", "brand_manager"))):
    total = sum(s.get("prob", 0) for s in body.get("slabs", []))
    if round(total) != 100:
        raise HTTPException(400, f"Prize probabilities must sum to 100 (got {total})")
    doc = {**body, "id": gen_id(), "used_points": 0, "demo": False, "created_at": iso()}
    await db.games.insert_one(doc)
    return clean(doc)


@router.patch("/games/{gid}")
async def update_game(gid: str, body: dict, user: dict = Depends(require_roles("super_admin", "group_admin", "brand_manager"))):
    if "slabs" in body:
        total = sum(s.get("prob", 0) for s in body["slabs"])
        if round(total) != 100:
            raise HTTPException(400, f"Prize probabilities must sum to 100 (got {total})")
    body.pop("id", None)
    await db.games.update_one({"id": gid}, {"$set": body})
    return clean(await db.games.find_one({"id": gid}))


class PlayBody(BaseModel):
    customer_id: str


@router.post("/games/{gid}/play")
async def play_game(gid: str, body: PlayBody):
    import random
    game = await db.games.find_one({"id": gid})
    if not game or not game.get("enabled"):
        raise HTTPException(400, "Game is not available")
    plays = await db.game_plays.count_documents({"game_id": gid, "customer_id": body.customer_id})
    if plays >= game.get("max_plays_per_customer", 1):
        raise HTTPException(409, "You have already used your plays for this game")
    # server-side secure-ish randomness by weighted slabs
    slabs = game["slabs"]
    r = random.uniform(0, 100)
    cum = 0
    chosen = slabs[-1]
    for s in slabs:
        cum += s["prob"]
        if r <= cum:
            chosen = s
            break
    won = chosen["points"] > 0
    play = {"id": gen_id(), "game_id": gid, "customer_id": body.customer_id, "brand_id": game["brand_id"],
            "game_type": game["game_type"], "won": won, "prize_label": chosen["label"],
            "prize_points": chosen["points"], "demo": game.get("demo", False), "at": iso()}
    await db.game_plays.insert_one(play)
    if won:
        c = await db.customers.find_one({"id": body.customer_id})
        bid = game["brand_id"] if game["brand_id"] != "ALL" else (c.get("brands") or ["brownsugar"])[0]
        await post_ledger(body.customer_id, bid, "game_win", chosen["points"], "game", gid,
                          f"Game win: {chosen['label']}", demo=game.get("demo", False))
        await db.games.update_one({"id": gid}, {"$inc": {"used_points": chosen["points"]}})
    return {"won": won, "prize_label": chosen["label"], "prize_points": chosen["points"], "play_id": play["id"]}


# ---------------- Feedback ----------------
@router.get("/feedback/sets")
async def feedback_sets(user: dict = Depends(get_current_user)):
    return [clean(r) for r in await db.feedback_sets.find({}).to_list(100)]


@router.post("/feedback/sets")
async def create_feedback_set(body: dict, user: dict = Depends(require_roles("super_admin", "group_admin", "brand_manager"))):
    doc = {**body, "id": gen_id(), "enabled": True, "created_at": iso()}
    await db.feedback_sets.insert_one(doc)
    return clean(doc)


@router.get("/feedback/responses")
async def feedback_responses(user: dict = Depends(get_current_user), brand: Optional[str] = None):
    f = scope_filter(user, brand)
    rows = await db.feedback_responses.find(f).sort("at", -1).to_list(500)
    ratings = [r["rating"] for r in rows if r.get("rating")]
    avg = round(sum(ratings) / len(ratings), 2) if ratings else 0
    dist = {i: sum(1 for r in ratings if r == i) for i in range(1, 6)}
    return {"responses": [clean(r) for r in rows], "average": avg, "count": len(ratings), "distribution": dist}


class FeedbackBody(BaseModel):
    customer_id: str
    brand_id: str
    rating: int
    comment: Optional[str] = ""
    touchpoint: str = "after_scan"


@router.post("/feedback/responses")
async def submit_feedback(body: FeedbackBody):
    doc = {**body.model_dump(), "id": gen_id(), "demo": False, "at": iso()}
    await db.feedback_responses.insert_one(doc)
    if body.rating <= 2:
        await db.support_cases.insert_one({"id": gen_id(), "customer_id": body.customer_id,
                                           "brand_id": body.brand_id, "reason": "Low feedback rating",
                                           "status": "open", "at": iso()})
    return {"ok": True}
