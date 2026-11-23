"""Campaigns, redemptions/payouts, reports, team, settings, WhatsApp simulator + AI."""
import os
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional
from core import (db, get_current_user, require_roles, scope_filter, user_brand_ids,
                  clean, gen_id, iso, audit, hash_password, ROLES)
import report_logic as RL
import wa_bot
import providers

router = APIRouter()


# ---------------- Overview ----------------
@router.get("/overview")
async def overview(user: dict = Depends(get_current_user), brand: Optional[str] = None):
    f = scope_filter(user, brand)
    members = await db.customers.count_documents({"brands": f["brand_id"]} if "brand_id" in f else {})
    issued_match = {**f, "type": {"$in": list(RL.ISSUANCE_TYPES)}, "points": {"$gt": 0}}
    earn = await db.ledger_entries.aggregate([{"$match": issued_match},
                                              {"$group": {"_id": None, "s": {"$sum": "$points"}}}]).to_list(1)
    redeemed = await db.redemptions.aggregate([{"$match": {**f, "status": "succeeded"}},
                                               {"$group": {"_id": None, "s": {"$sum": "$amount_paise"}}}]).to_list(1)
    scans = await db.qr_claims.count_documents(f)
    nps = await db.feedback_responses.aggregate([{"$match": f}, {"$group": {"_id": None, "a": {"$avg": "$rating"}}}]).to_list(1)
    plays = await db.game_plays.count_documents(f)
    pending_payouts = await db.payouts.count_documents({**f, "status": {"$in": ["processing", "queued", "unknown"]}})
    # daily scan trend (last 14 claims grouped by date)
    trend = {}
    async for c in db.qr_claims.find(f).sort("at", -1).limit(400):
        d = c["at"][:10]
        trend[d] = trend.get(d, 0) + 1
    trend_list = [{"date": k, "scans": v} for k, v in sorted(trend.items())][-14:]
    by_brand = []
    async for r in db.ledger_entries.aggregate([{"$match": issued_match},
                                                {"$group": {"_id": "$brand_id", "pts": {"$sum": "$points"}}}]):
        by_brand.append({"brand_id": r["_id"], "points": r["pts"]})
    return {
        "members": members,
        "points_issued": (earn[0]["s"] if earn else 0),
        "payouts_paise": (redeemed[0]["s"] if redeemed else 0),
        "scans": scans, "game_plays": plays, "pending_payouts": pending_payouts,
        "nps": round(nps[0]["a"], 2) if nps and nps[0]["a"] else 0,
        "trend": trend_list, "by_brand": by_brand,
    }


# ---------------- Campaigns ----------------
@router.get("/campaigns")
async def list_campaigns(user: dict = Depends(get_current_user), brand: Optional[str] = None):
    f = scope_filter(user, brand)
    return [clean(r) for r in await db.campaigns.find(f).sort("created_at", -1).to_list(200)]


@router.post("/campaigns")
async def create_campaign(body: dict, user: dict = Depends(require_roles("super_admin", "group_admin", "brand_manager", "operations"))):
    doc = {**body, "id": gen_id(), "status": "draft", "audience_count": 0, "demo": False, "created_at": iso()}
    await db.campaigns.insert_one(doc)
    return clean(doc)


@router.post("/campaigns/{cid}/preview-audience")
async def preview_audience(cid: str, user: dict = Depends(get_current_user)):
    camp = await db.campaigns.find_one({"id": cid})
    if not camp:
        raise HTTPException(404, "Campaign not found")
    q = {"brands": camp["brand_id"]} if camp.get("brand_id") and camp["brand_id"] != "ALL" else {}
    seg = camp.get("segment", {})
    if seg.get("consent"):
        q["marketing_opt_in"] = True
    count = await db.customers.count_documents(q)
    excluded_optout = await db.customers.count_documents({**q, "marketing_opt_in": False}) if not seg.get("consent") else 0
    await db.campaigns.update_one({"id": cid}, {"$set": {"audience_count": count}})
    return {"audience_count": count, "excluded_opt_out": excluded_optout,
            "channel_status": "sandbox - no real messages sent"}


@router.post("/campaigns/{cid}/send")
async def send_campaign(cid: str, user: dict = Depends(require_roles("super_admin", "group_admin"))):
    camp = await db.campaigns.find_one({"id": cid})
    if not camp:
        raise HTTPException(404, "Campaign not found")
    settings = await db.settings.find_one({"id": "program"})
    if settings.get("whatsapp_status") != "configured":
        await db.campaigns.update_one({"id": cid}, {"$set": {"status": "blocked"}})
        await audit(user, "campaign.send.blocked", "campaign", cid)
        return {"ok": False, "status": "blocked",
                "message": "Live send unavailable: WhatsApp Business API is Not Configured. Audience & template saved."}
    await db.campaigns.update_one({"id": cid}, {"$set": {"status": "sent", "sent_at": iso()}})
    return {"ok": True, "status": "sent"}


# ---------------- Redemptions / Payouts ----------------
class RedeemBody(BaseModel):
    customer_id: str
    brand_id: str
    points: int
    upi: str


async def _brand_balance(customer_id, brand_id):
    agg = await db.ledger_entries.aggregate([{"$match": {"customer_id": customer_id, "brand_id": brand_id}},
                                             {"$group": {"_id": None, "s": {"$sum": "$points"}}}]).to_list(1)
    return agg[0]["s"] if agg else 0


@router.post("/redemptions")
async def create_redemption(body: RedeemBody):
    settings = await db.settings.find_one({"id": "program"})
    if body.points < settings["min_redeem_points"]:
        raise HTTPException(400, f"Minimum redemption is {settings['min_redeem_points']} points")
    if "@" not in body.upi:
        raise HTTPException(400, "Enter a valid UPI ID (format check only, not ownership verification)")
    bal = await _brand_balance(body.customer_id, body.brand_id)
    if body.points > bal:
        raise HTTPException(400, f"Insufficient points. Available: {bal}")
    rid = gen_id()
    amount = body.points * settings["points_to_paise"]
    # reserve
    await db.ledger_entries.insert_one({"id": gen_id(), "customer_id": body.customer_id, "brand_id": body.brand_id,
        "type": "redeem_reserve", "points": -body.points, "ref_type": "redemption", "ref_id": rid,
        "reason": "Redemption reserve", "demo": False, "at": iso()})
    await db.redemptions.insert_one({"id": rid, "customer_id": body.customer_id, "brand_id": body.brand_id,
        "points": body.points, "amount_paise": amount, "upi": body.upi, "status": "processing",
        "demo": False, "created_at": iso()})
    payout_id = gen_id()
    await db.payouts.insert_one({"id": payout_id, "redemption_id": rid, "customer_id": body.customer_id,
        "brand_id": body.brand_id, "amount_paise": amount, "status": "processing", "utr": None,
        "idempotency_key": rid, "demo": False, "created_at": iso()})
    return {"ok": True, "redemption_id": rid, "amount_paise": amount, "status": "processing",
            "message": "Payout submitted to sandbox rail. Status will update after reconciliation."}


@router.get("/redemptions")
async def list_redemptions(user: dict = Depends(get_current_user), brand: Optional[str] = None):
    f = scope_filter(user, brand)
    rows = await db.redemptions.find(f).sort("created_at", -1).to_list(500)
    out = []
    masked = user.get("role") == "support"
    for r in rows:
        r = clean(r)
        if masked and r.get("upi"):
            r["upi"] = "****@****"
        out.append(r)
    return out


@router.get("/payouts")
async def list_payouts(user: dict = Depends(require_roles("super_admin", "group_admin", "finance", "analyst")),
                       brand: Optional[str] = None):
    f = scope_filter(user, brand)
    rows = await db.payouts.find(f).sort("created_at", -1).to_list(500)
    summary = {}
    for st in ["queued", "processing", "succeeded", "failed", "unknown", "reversed"]:
        summary[st] = await db.payouts.count_documents({**f, "status": st})
    funded = await db.payouts.aggregate([{"$match": {**f, "status": "succeeded"}},
                                         {"$group": {"_id": None, "s": {"$sum": "$amount_paise"}}}]).to_list(1)
    return {"payouts": [clean(r) for r in rows], "summary": summary,
            "disbursed_paise": funded[0]["s"] if funded else 0,
            "provider_balance": "unavailable (sandbox - payout partner not connected)"}


@router.post("/payouts/{pid}/reconcile")
async def reconcile_payout(pid: str, outcome: str,
                           user: dict = Depends(require_roles("super_admin", "group_admin", "finance"))):
    p = await db.payouts.find_one({"id": pid})
    if not p:
        raise HTTPException(404, "Payout not found")
    if p["status"] in ("succeeded", "failed", "reversed"):
        raise HTTPException(409, f"Payout is already in terminal state '{p['status']}'; cannot reconcile again")
    if outcome not in ("succeeded", "failed"):
        raise HTTPException(400, "Outcome must be succeeded or failed")
    utr = None
    if p.get("provider") == "razorpayx":
        try:
            r = await (providers.rzp_get_payout(p["provider_payout_id"]) if p.get("provider_payout_id")
                       else providers.rzp_find_payout_by_ref(p["idempotency_key"]))
        except Exception:
            raise HTTPException(503, "Could not reach RazorpayX to confirm this payout; try again shortly")
        pst = (r or {}).get("status")
        if outcome == "succeeded" and pst != "processed":
            raise HTTPException(409, f"RazorpayX shows this payout as '{pst or 'not found'}', so it cannot be marked succeeded")
        if outcome == "failed" and r and pst not in ("rejected", "failed", "cancelled", "reversed"):
            raise HTTPException(409, f"RazorpayX shows this payout as '{pst}'. Cancel or fail it in RazorpayX first, to avoid paying twice")
        utr = (r or {}).get("utr")
    if not await wa_bot.finalize_payout(pid, outcome, utr):
        raise HTTPException(409, "Payout was finalized concurrently")
    await audit(user, "payout.reconcile", "payout", pid, {"outcome": outcome})
    return {"ok": True, "status": outcome}


# ---------------- Reports ----------------
@router.get("/reports/{rtype}")
async def report(rtype: str, user: dict = Depends(get_current_user), brand: Optional[str] = None):
    f = scope_filter(user, brand)
    masked = user.get("role") == "support"
    cust_f = {}
    if "brand_id" in f:
        cust_f["brands"] = f["brand_id"]
    if rtype == "registration":
        customers = await db.customers.find(cust_f).to_list(None)
        ids = [c["id"] for c in customers]
        ledger = await db.ledger_entries.find({**f, "customer_id": {"$in": ids}}).to_list(None)
        rows = RL.build_registration_rows(customers, ledger, masked)
        by_brand = []
        for b in await db.brands.find({}).to_list(None):
            if cust_f.get("brands") and not (b["id"] == cust_f["brands"] or (isinstance(cust_f["brands"], dict) and b["id"] in cust_f["brands"].get("$in", []))):
                continue
            by_brand.append({"brand": b["name"], "customers": sum(1 for c in customers if b["id"] in (c.get("brands") or []))})
        consented = sum(1 for c in customers if c.get("consent"))
        return {"group_customers": len(customers), "consented": consented, "by_brand": by_brand,
                "customers": rows, "registration_brand_status": RL.REGISTRATION_BRAND_STATUS,
                "note": "A customer engaging multiple brands is ONE group customer; brand counts are not additive. "
                        "'Registered from brand' awaits client definition, so all brands joined are shown instead. "
                        "Earned/burned/balance use signed-ledger meanings."}
    if rtype == "points_issued":
        ledger = await db.ledger_entries.find({**f, "type": {"$in": list(RL.ISSUANCE_TYPES)}, "points": {"$gt": 0}}).to_list(None)
        cids = list({e["customer_id"] for e in ledger})
        customers = await db.customers.find({"id": {"$in": cids}}).to_list(None)
        rows = RL.build_points_issued_rows(customers, ledger, masked)
        return {"total_points_issued": sum(r["total_issued"] for r in rows), "customers_count": len(rows),
                "credit_entries": len(ledger), "customers": rows,
                "note": "Points issued = scan + scheme bonus + game wins + positive manual adjustments. Released redemption reserves are reversals, not issuance."}
    if rtype == "behaviour":
        customers = await db.customers.find(cust_f).to_list(None)
        ids = [c["id"] for c in customers]
        claims = await db.qr_claims.find({**f, "customer_id": {"$in": ids}}).to_list(None)
        ledger = await db.ledger_entries.find({**f, "customer_id": {"$in": ids}, "points": {"$gt": 0},
                                               "type": {"$ne": "redeem_release"}}).to_list(None)
        plays = await db.game_plays.find({**f, "customer_id": {"$in": ids}}).to_list(None)
        rows = RL.build_behaviour_rows(customers, claims, ledger, plays, masked)
        return {"valid_scans": len(claims),
                "points_earned": sum(x.get("points", 0) for x in ledger),
                "customers": rows}
    if rtype == "fund_transfer":
        payouts = await db.payouts.find(f).to_list(None)
        pids = list({p.get("customer_id") for p in payouts})
        customers = await db.customers.find({"id": {"$in": pids}}).to_list(None)
        rows = RL.build_fund_transfer_rows(customers, payouts, masked)
        return {"customers": rows,
                "note": "Customer-wise fund transfer summary (succeeded = disbursed). Transaction-level actions live under UPI Transfer; do not double-count."}
    if rtype == "upi_transfer":
        payouts = await db.payouts.find(f).sort("created_at", -1).to_list(None)
        customers = await db.customers.find({"id": {"$in": list({p.get("customer_id") for p in payouts})}}).to_list(None)
        return {"rows": RL.build_upi_rows(customers, payouts, masked),
                "note": "UPI Transfer is the transaction-level view of the same canonical payout records; do not double-count."}
    if rtype == "gaming":
        plays = await db.game_plays.find(f).to_list(None)
        customers = await db.customers.find({"id": {"$in": list({p.get("customer_id") for p in plays})}}).to_list(None)
        wins = sum(1 for p in plays if p.get("won"))
        return {"plays": len(plays), "wins": wins, "no_wins": len(plays) - wins,
                "prize_points": sum(p.get("prize_points", 0) for p in plays if p.get("won")),
                "customers": RL.build_gaming_rows(customers, plays, masked)}
    if rtype == "feedback":
        rows = await db.feedback_responses.find(f).to_list(None)
        customers = await db.customers.find({"id": {"$in": list({r.get("customer_id") for r in rows})}}).to_list(None)
        ratings = [r["rating"] for r in rows if r.get("rating")]
        return {"responses": len(rows), "average": round(sum(ratings) / len(ratings), 2) if ratings else 0,
                "distribution": {i: sum(1 for r in ratings if r == i) for i in range(1, 6)},
                "customers": RL.build_feedback_rows(customers, rows, masked)}
    if rtype == "scheme":
        schemes = await db.schemes.find(f).to_list(None)
        bonus = await db.ledger_entries.find({**f, "type": "scheme_bonus"}).to_list(None)
        customers = await db.customers.find({"id": {"$in": list({e["customer_id"] for e in bonus})}}).to_list(None)
        return {"schemes": [{"name": s["name"], "used_budget_points": s.get("used_budget_points", 0),
                             "total_budget_points": s.get("total_budget_points", 0)} for s in schemes],
                "customers": RL.build_scheme_customer_rows(customers, bonus, {s["id"]: s["name"] for s in schemes}, masked)}
    raise HTTPException(404, "Unknown report type")


# ---------------- Team / Users ----------------
@router.get("/users")
async def list_users(user: dict = Depends(require_roles("super_admin", "group_admin"))):
    rows = await db.users.find({}).to_list(100)
    out = []
    for r in rows:
        r = clean(r)
        r.pop("password_hash", None)
        out.append(r)
    return out


class UserBody(BaseModel):
    email: str
    name: str
    role: str
    password: str
    brand_access: list = []


@router.post("/users")
async def create_user(body: UserBody, user: dict = Depends(require_roles("super_admin", "group_admin"))):
    if body.role not in ROLES:
        raise HTTPException(400, "Invalid role")
    if await db.users.find_one({"email": body.email.lower()}):
        raise HTTPException(400, "Email already exists")
    doc = {"id": gen_id(), "email": body.email.lower(), "name": body.name, "role": body.role,
           "brand_access": body.brand_access, "password_hash": hash_password(body.password), "created_at": iso()}
    await db.users.insert_one(doc)
    await audit(user, "user.create", "user", doc["id"], {"role": body.role})
    doc = clean(doc)
    doc.pop("password_hash", None)
    return doc


@router.patch("/users/{uid}")
async def update_user(uid: str, body: dict, user: dict = Depends(require_roles("super_admin", "group_admin"))):
    body.pop("id", None)
    body.pop("password_hash", None)
    if "password" in body:
        body["password_hash"] = hash_password(body.pop("password"))
    await db.users.update_one({"id": uid}, {"$set": body})
    await audit(user, "user.update", "user", uid)
    return {"ok": True}


@router.get("/roles")
async def roles(user: dict = Depends(get_current_user)):
    return ROLES


# ---------------- Settings ----------------
@router.get("/settings")
async def get_settings(user: dict = Depends(get_current_user)):
    return clean(await db.settings.find_one({"id": "program"}))


@router.patch("/settings")
async def update_settings(body: dict, user: dict = Depends(require_roles("super_admin", "group_admin", "finance"))):
    body.pop("id", None)
    body["updated_at"] = iso()
    await db.settings.update_one({"id": "program"}, {"$set": body})
    await audit(user, "settings.update", "settings", "program", body)
    return clean(await db.settings.find_one({"id": "program"}))


@router.get("/audit")
async def audit_log(user: dict = Depends(require_roles("super_admin", "group_admin")), limit: int = 100):
    return [clean(r) for r in await db.audit_events.find({}).sort("at", -1).limit(limit).to_list(limit)]


# ---------------- Simulator scenario (public) ----------------
@router.get("/sim/scenario")
async def sim_scenario():
    """Returns an available active (demo) QR token so the consumer journey can run end-to-end."""
    t = await db.qr_tokens.find_one({"status": "active", "demo": True})
    if not t:
        t = await db.qr_tokens.find_one({"status": "active"})
    if not t:
        raise HTTPException(404, "No active QR tokens available. Create and activate a batch first.")
    brand = await db.brands.find_one({"id": t["brand_id"]})
    sku = await db.skus.find_one({"id": t["sku_id"]})
    return {"token": t["token"], "brand": clean(brand), "sku_name": sku["name"] if sku else "",
            "base_reward_points": t.get("base_reward_points")}


# ---------------- WhatsApp AI help (simulator) ----------------
class ChatBody(BaseModel):
    customer_id: Optional[str] = None
    message: str


@router.post("/sim/chat")
async def sim_chat(body: ChatBody):
    """AI language layer: explains verified account info only. Cannot invent balances or approve transfers."""
    context = "The customer is not yet identified."
    if body.customer_id:
        c = await db.customers.find_one({"id": body.customer_id})
        if c:
            agg = {}
            async for r in db.ledger_entries.aggregate([{"$match": {"customer_id": body.customer_id}},
                                                        {"$group": {"_id": "$brand_id", "s": {"$sum": "$points"}}}]):
                agg[r["_id"]] = r["s"]
            payouts = await db.payouts.find({"customer_id": body.customer_id}).sort("created_at", -1).to_list(5)
            context = (f"Customer {c['name']} balances by brand: {agg}. "
                       f"Recent payouts: {[{'amt_rupees': p['amount_paise']/100, 'status': p['status'], 'utr': p.get('utr')} for p in payouts]}.")
    sys = ("You are the SUGAR Cosmetics Group Rewards assistant, Powered by TagnPay. "
           "Only state facts from the VERIFIED CONTEXT. Never invent balances, points, or payout status. "
           "You cannot change rules, pick game results, or approve transfers. Keep replies short and friendly. "
           f"VERIFIED CONTEXT: {context}")
    try:
        from emergentintegrations.llm.chat import LlmChat, UserMessage
        chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=body.customer_id or gen_id(),
                       system_message=sys).with_model("anthropic", "claude-sonnet-5-5")
        reply = await chat.send_message(UserMessage(text=body.message))
        return {"reply": reply if isinstance(reply, str) else str(reply)}
    except Exception as e:
        return {"reply": "I can help with your points, passbook, redemption and games. "
                         "For exact figures please check your passbook. (AI assistant temporarily unavailable.)",
                "error": str(e)}
