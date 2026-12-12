"""WhatsApp bot admin + Karix/RazorpayX webhooks + reward catalogue/orders + reminder cron."""
import os
import hmac
import json
import asyncio
import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Request
from core import db, gen_id, iso, get_current_user, require_roles, scope_filter, audit, clean
import providers as P
import wa_texts as W
import wa_bot as B

router = APIRouter()
log = logging.getLogger("routes_wa")
ADMIN = ("super_admin", "group_admin")
OPS = ("super_admin", "group_admin", "brand_manager", "operations")
_bg = set()


def _spawn(coro):
    t = asyncio.create_task(coro)
    _bg.add(t)
    t.add_done_callback(_bg.discard)


# ---------------- status / settings ----------------
@router.get("/wa/status")
async def wa_status(request: Request, user: dict = Depends(require_roles(*ADMIN))):
    s = await B.bot_settings()
    return {"karix_api_key": P.karix_configured(), "karix_dn_rule_id": bool(os.environ.get("KARIX_WEBHOOK_DN_ID")),
            "razorpayx": P.rzp_configured(), "razorpayx_webhook_secret": bool(os.environ.get("RAZORPAYX_WEBHOOK_SECRET")),
            "bot_enabled": s["enabled"], "upi_enabled": s.get("upi_enabled"), "razorpayx_mode": "test" if P.rzp_test_mode() else "live", "sender_number": s["sender_number"],
            "karix_webhook_path": f"/api/wa/karix/webhook/{s['webhook_token']}",
            "razorpayx_webhook_path": "/api/payouts/razorpayx/webhook",
            "live": P.karix_configured() and s["enabled"]}


@router.get("/wa/settings")
async def get_wa_settings(user: dict = Depends(require_roles(*ADMIN))):
    s = await B.bot_settings()
    s.pop("webhook_token", None)
    return s


@router.patch("/wa/settings")
async def patch_wa_settings(body: dict, user: dict = Depends(require_roles(*ADMIN))):
    allowed = {k: v for k, v in body.items() if k in B.BOT_DEFAULTS and k != "id"}
    if "public_app_url" in allowed:
        u = str(allowed["public_app_url"] or "").strip().rstrip("/")
        if u and not u.startswith("https://"):
            raise HTTPException(400, "App web address must start with https://")
        allowed["public_app_url"] = u
    if "coupon_offer_text" in allowed and not 3 <= len(str(allowed["coupon_offer_text"]).strip()) <= 300:
        raise HTTPException(400, "Coupon offer text must be 3-300 characters")
    for k in ("upi_enabled", "enabled", "maintenance_mode", "coupon_enabled"):
        if k in allowed and not isinstance(allowed[k], bool):
            raise HTTPException(400, f"{k} must be on or off")
    if "reg_reminder_hours" in allowed and (isinstance(allowed["reg_reminder_hours"], bool) or not isinstance(allowed["reg_reminder_hours"], (int, float)) or allowed["reg_reminder_hours"] <= 0):
        raise HTTPException(400, "reg_reminder_hours must be more than 0")
    for k in ("coupon_valid_days", "delivery_days", "scan_limit_per_day", "upi_limit_rupees", "upi_lock_hours", "maintenance_minutes", "inactivity_minutes"):
        if k in allowed and (not isinstance(allowed[k], int) or isinstance(allowed[k], bool) or allowed[k] < 1):
            raise HTTPException(400, f"{k} must be a whole number of 1 or more")
    if "display_brand_name" in allowed:
        allowed["display_brand_name"] = " ".join(str(allowed["display_brand_name"] or "").split())
        if not 2 <= len(allowed["display_brand_name"]) <= 40:
            raise HTTPException(400, "Brand name shown in messages must be 2-40 characters")
    if "sender_number" in allowed:
        d = "".join(ch for ch in str(allowed["sender_number"]) if ch.isdigit())
        if len(d) == 10:
            d = "91" + d
        if len(d) != 12:
            raise HTTPException(400, "Sender number must be a 10-digit Indian mobile number")
        allowed["sender_number"] = d
    if "non_serviceable_pincodes" in allowed:
        pins = allowed["non_serviceable_pincodes"]
        if isinstance(pins, str):
            pins = [p.strip() for p in pins.replace("\n", ",").split(",") if p.strip()]
        allowed["non_serviceable_pincodes"] = [p for p in pins if B.PIN_RE.match(p)]
    await B.bot_settings()
    await db.settings.update_one({"id": "wa_bot"}, {"$set": {**allowed, "updated_at": iso()}})
    await audit(user, "wa.settings.update", "settings", "wa_bot", allowed)
    return await get_wa_settings(user)


# ---------------- message templates ----------------
@router.get("/wa/templates")
async def list_templates(user: dict = Depends(require_roles(*ADMIN))):
    ov = {(o["key"], o["lang"]): o["text"] async for o in db.wa_templates.find({})}
    return {"languages": W.LANGS, "templates": [
        {"key": k, "buttons": W.BUTTONS.get(k, []),
         "texts": {lg: {"default": v.get(lg, v["en"]), "override": ov.get((k, lg))} for lg in W.LANGS}}
        for k, v in W.T.items()]}


@router.put("/wa/templates/{key}/{lang}")
async def set_template(key: str, lang: str, body: dict, user: dict = Depends(require_roles(*ADMIN))):
    if key not in W.T or lang not in W.LANGS:
        raise HTTPException(404, "Unknown message or language")
    text = (body.get("text") or "").strip()
    if not text:
        await db.wa_templates.delete_one({"key": key, "lang": lang})
        await audit(user, "wa.template.reset", "wa_template", f"{key}:{lang}")
        return {"ok": True, "reset": True}
    if len(text) > 1024:
        raise HTTPException(400, "Message must be 1024 characters or less")
    await db.wa_templates.update_one({"key": key, "lang": lang}, {"$set": {"text": text, "updated_at": iso(), "by": user["email"]}}, upsert=True)
    await audit(user, "wa.template.update", "wa_template", f"{key}:{lang}")
    return {"ok": True}


# ---------------- conversations / test chat ----------------
@router.get("/wa/conversations")
async def conversations(user: dict = Depends(require_roles(*ADMIN, "support", "operations"))):
    masked = user.get("role") == "support"
    rows = await db.wa_messages.aggregate([{"$sort": {"at": -1}}, {"$group": {"_id": "$phone", "last": {"$first": "$$ROOT"}, "count": {"$sum": 1}}},
                                           {"$sort": {"last.at": -1}}, {"$limit": 200}]).to_list(200)
    out = []
    for r in rows:
        c = await db.customers.find_one(B.phone_q(r["_id"]), {"name": 1, "_id": 0})
        ph = r["_id"]
        out.append({"phone": ph[:3] + "****" + ph[-2:] if masked else ph, "raw_phone": None if masked else ph, "name": (c or {}).get("name"),
                    "count": r["count"], "last_text": (r["last"].get("text") or "")[:80], "last_at": r["last"]["at"],
                    "last_status": r["last"].get("status"), "test": r["last"].get("test")})
    return out


@router.get("/coupons")
async def list_coupons(user: dict = Depends(require_roles(*ADMIN, "operations", "brand_manager")), brand: Optional[str] = None):
    f = scope_filter(user, brand)
    return [clean(c) for c in await db.coupons.find(f).sort("created_at", -1).to_list(500)]


@router.get("/wa/conversations/{phone}")
async def conversation(phone: str, user: dict = Depends(require_roles(*ADMIN, "operations"))):
    rows = await db.wa_messages.find({"phone": B.norm_phone(phone)}).sort("at", 1).to_list(500)
    return [clean(r) for r in rows]


@router.post("/wa/test")
async def test_chat(body: dict, request: Request, user: dict = Depends(require_roles(*ADMIN))):
    phone = body.get("phone") or ""
    if len("".join(ch for ch in phone if ch.isdigit())) not in (10, 12):
        raise HTTPException(400, "Enter a 10-digit test mobile number")
    real = await db.customers.find_one({**B.phone_q(B.norm_phone(phone)), "demo": {"$ne": True}})
    if real:
        raise HTTPException(400, "This number belongs to a real member. Use a test number in Test Chat.")
    kind = body.get("kind") or ("button" if body.get("button_id") else "text")
    base = (request.headers.get("origin") or "").rstrip("/")
    out = await B.handle_inbound(phone, kind, body.get("text") or "", body.get("button_id"), test=True, button_title=body.get("button_title"),
                                 base=base, profile_name=body.get("profile_name") or "Test Member")
    return {"replies": out}


# ---------------- Beauty Club agent (public, link-authenticated) ----------------
async def _link(token: str) -> dict:
    ln = await db.agent_links.find_one({"token": token})
    if not ln or ln["expires_at"] < iso():
        raise HTTPException(401, "This Beauty Club link has expired. Scan a QR code or message us on WhatsApp for a new one.")
    return ln


@router.get("/club/{token}")
async def club_open(token: str):
    ln = await _link(token)
    cust = await db.customers.find_one({"id": ln["customer_id"]}) or {}
    hist = await db.wa_messages.find({"phone": ln["phone"], "channel": "web"}).sort("at", -1).to_list(80)
    if not hist:
        await B.handle_inbound(ln["phone"], "open", test=ln.get("test", False), channel="web")
        hist = await db.wa_messages.find({"phone": ln["phone"], "channel": "web"}).sort("at", -1).to_list(80)
    s = await B.bot_settings()
    return {"name": cust.get("name"), "brand": s.get("display_brand_name"), "language": cust.get("language", "en"),
            "summary": await _summary(ln, s),
            "messages": [{"id": m["id"], "direction": m["direction"], "text": m.get("text"), "key": m.get("key"), "buttons": m.get("buttons") or [],
                          "list": m.get("list"), "at": m["at"]} for m in reversed(hist)]}


@router.post("/club/{token}/message")
async def club_message(token: str, body: dict):
    ln = await _link(token)
    text = str(body.get("text") or "")[:500]
    bid = body.get("button_id")
    if not text.strip() and not bid:
        raise HTTPException(400, "Message is empty")
    out = await B.handle_inbound(ln["phone"], "button" if bid else "text", text, bid, test=ln.get("test", False),
                                 button_title=body.get("button_title"), channel="web")
    return {"replies": out, "summary": await _summary(ln, await B.bot_settings())}


async def _summary(ln: dict, s: dict) -> dict:
    cid = ln["customer_id"]
    prog = await db.settings.find_one({"id": "program"}) or {}
    bal = (await B.brand_balances(cid)).get(s["brand_id"], 0)
    cp = await db.coupons.find_one({"customer_id": cid}, {"_id": 0, "code": 1, "offer": 1, "expires_at": 1, "status": 1}, sort=[("created_at", -1)])
    if cp and cp["status"] == "issued" and cp["expires_at"] < iso():
        cp["status"] = "expired"
    od = await db.reward_orders.find_one({"customer_id": cid}, {"_id": 0, "order_no": 1, "product_name": 1, "status": 1, "created_at": 1}, sort=[("created_at", -1)])
    return {"balance": bal, "worth": f"{bal * prog.get('points_to_paise', 25) / 100:.2f}", "coupon": cp, "order": od}


@router.get("/club/{token}/manifest.json")
async def club_manifest(token: str):
    s = await B.bot_settings()
    name = f"Beauty Club · {s.get('display_brand_name') or 'Brown Sugar'}"
    return {"name": name, "short_name": "Beauty Club", "start_url": f"/club/me?t={token}", "scope": "/club/", "display": "standalone",
            "background_color": "#efeae2", "theme_color": "#008069",
            "icons": [{"src": "/club-icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
                      {"src": "/club-icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}]}


# ---------------- Karix webhook (inbound + delivery reports) ----------------
def _find_msg(p: dict) -> dict:
    """Locate the inbound message across Karix RCM, Karix v2 (data) and Meta Cloud-style envelopes."""
    for cand in ((p.get("eventContent") or {}).get("message"), p.get("message"), p.get("data")):
        if isinstance(cand, dict) and cand.get("from"):
            return cand
    try:
        m = p["entry"][0]["changes"][0]["value"]["messages"][0]
        return m if m.get("from") else {}
    except (KeyError, IndexError, TypeError):
        return {}


def _text_of(msg: dict) -> str:
    for v in (msg.get("text"), msg.get("content"), msg.get("body")):
        if isinstance(v, dict):
            v = v.get("body") or v.get("text")
        if isinstance(v, str) and v.strip():
            return v
    return ""


def parse_karix(p: dict) -> dict:
    msg = _find_msg(p)
    if msg.get("from"):
        ctype = (msg.get("contentType") or msg.get("type") or "text").lower()
        text, bid, title = "", None, None
        if ctype == "text":
            text = _text_of(msg)
        elif ctype in ("button", "interactive"):
            btn = msg.get("button") or {}
            inter = msg.get("interactive") or {}
            rep = inter.get("button_reply") or inter.get("list_reply") or {}
            bid = rep.get("id") or btn.get("payload")
            title = rep.get("title") or btn.get("text")
            if bid and bid not in W.LABELS and not bid.startswith(("lang_", "prod_")):
                text, bid = title or bid, None
            ctype = "button" if bid else "text"
        prof = msg.get("profile") or (((p.get("contacts") or [{}])[0]) if isinstance(p.get("contacts"), list) else {}).get("profile") or {}
        name = msg.get("senderName") or (p.get("data") or {}).get("senderName") or prof.get("name") or (p.get("eventContent") or {}).get("senderName")
        if not name:
            try:
                name = p["entry"][0]["changes"][0]["value"]["contacts"][0]["profile"]["name"]
            except (KeyError, IndexError, TypeError):
                name = None
        return {"type": "inbound", "from": msg["from"], "id": msg.get("id"), "kind": ctype if ctype in ("text", "button") else "other",
                "text": text or "", "button_id": bid, "button_title": title, "name": name}
    na = p.get("notificationAttributes") or {}
    ev = p.get("events") or {}
    mid = ev.get("mid") or p.get("mid")
    if mid and (na.get("status") or ev.get("eventType")):
        return {"type": "dn", "mid": mid, "status": (na.get("status") or ev.get("eventType") or "").lower(), "reason": na.get("reason")}
    return {"type": "unknown"}


async def _process_karix(payload: dict, base: str = ""):
    ev = parse_karix(payload)
    if ev["type"] == "inbound":
        if ev.get("id"):
            try:
                await db.wa_inbound_ids.insert_one({"_id": ev["id"], "at": iso()})
            except Exception:
                return
        await B.handle_inbound(ev["from"], ev["kind"], ev["text"], ev["button_id"], button_title=ev.get("button_title"),
                               base=base, profile_name=ev.get("name"))
    elif ev["type"] == "dn":
        await db.wa_messages.update_one({"mid": ev["mid"]}, {"$set": {"delivery_status": ev["status"], "delivery_reason": ev.get("reason"), "delivery_at": iso()}})


@router.post("/wa/karix/webhook/{token}")
async def karix_webhook(token: str, request: Request):
    s = await B.bot_settings()
    if not hmac.compare_digest(token, s["webhook_token"]):
        raise HTTPException(401, "Invalid webhook token")
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(400, "Invalid JSON")
    await db.wa_webhook_events.insert_one({"id": gen_id(), "payload": payload, "at": iso()})
    items = payload if isinstance(payload, list) else [payload]
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    base = f"https://{host}" if host else ""
    for it in items:
        _spawn(_process_karix(it, base))
    return {"ok": True}


# ---------------- RazorpayX webhook ----------------
@router.post("/payouts/razorpayx/webhook")
async def razorpayx_webhook(request: Request):
    raw = await request.body()
    if not P.rzp_verify_signature(raw, request.headers.get("X-Razorpay-Signature", "")):
        raise HTTPException(401, "Invalid signature")
    ev = json.loads(raw)
    ent = ((ev.get("payload") or {}).get("payout") or {}).get("entity") or {}
    p = await db.payouts.find_one({"$or": [{"provider_payout_id": ent.get("id")}, {"idempotency_key": ent.get("reference_id")}]})
    if not p:
        return {"ok": True, "ignored": True}
    await db.payouts.update_one({"id": p["id"]}, {"$set": {"provider_status": ent.get("status"), "provider_payout_id": ent.get("id")}})
    event = ev.get("event")
    if event == "payout.processed":
        _spawn(B.finalize_payout(p["id"], "succeeded", ent.get("utr")))
    elif event in ("payout.failed", "payout.reversed", "payout.rejected"):
        _spawn(B.finalize_payout(p["id"], "failed"))
    return {"ok": True}


# ---------------- reward catalogue ----------------
def _reward_fields(body: dict, partial=False) -> dict:
    out = {}
    if "name" in body or not partial:
        name = " ".join(str(body.get("name") or "").split())
        if not (2 <= len(name) <= 24):
            raise HTTPException(400, "Reward name must be 2-24 characters (WhatsApp list limit)")
        out["name"] = name
    if "description" in body:
        out["description"] = str(body.get("description") or "")[:500]
    for k, lo in (("points_required", 1), ("stock", 0)):
        if k in body or not partial:
            v = body.get(k)
            if not isinstance(v, int) or isinstance(v, bool) or v < lo or v > 10_000_000:
                raise HTTPException(400, f"{k} must be a whole number of {lo} or more")
            out[k] = v
    if "active" in body:
        out["active"] = bool(body["active"])
    return out


@router.get("/rewards")
async def list_rewards(user: dict = Depends(get_current_user), brand: Optional[str] = None):
    f = scope_filter(user, brand)
    return [clean(r) for r in await db.rewards.find(f).sort("points_required", 1).to_list(None)]


@router.post("/rewards")
async def create_reward(body: dict, user: dict = Depends(require_roles(*OPS))):
    brand_id = body.get("brand_id")
    if not await db.brands.find_one({"id": brand_id}):
        raise HTTPException(400, "Valid brand is required")
    scope_filter(user, brand_id)
    doc = {"id": gen_id(), "brand_id": brand_id, "active": True, "description": "", **_reward_fields(body), "created_at": iso()}
    await db.rewards.insert_one(dict(doc))
    await audit(user, "reward.create", "reward", doc["id"], {"name": doc["name"]})
    return doc


@router.patch("/rewards/{rid}")
async def update_reward(rid: str, body: dict, user: dict = Depends(require_roles(*OPS))):
    r = await db.rewards.find_one({"id": rid})
    if not r:
        raise HTTPException(404, "Reward not found")
    scope_filter(user, r["brand_id"])
    upd = _reward_fields(body, partial=True)
    await db.rewards.update_one({"id": rid}, {"$set": {**upd, "updated_at": iso()}})
    await audit(user, "reward.update", "reward", rid, upd)
    return clean(await db.rewards.find_one({"id": rid}))


# ---------------- reward orders ----------------
@router.get("/orders")
async def list_orders(user: dict = Depends(get_current_user), brand: Optional[str] = None, status: Optional[str] = None):
    f = scope_filter(user, brand)
    if status:
        f["status"] = status
    rows = [clean(r) for r in await db.reward_orders.find(f).sort("created_at", -1).to_list(1000)]
    if user.get("role") == "support":
        for r in rows:
            r["phone"] = r["phone"][:3] + "****" + r["phone"][-2:]
            r["address"] = {"city": r["address"].get("city"), "state": r["address"].get("state")}
    return rows


NEXT = {"placed": ("dispatched", "cancelled"), "dispatched": ("delivered", "cancelled")}


@router.post("/orders/{oid}/status")
async def order_status(oid: str, body: dict, user: dict = Depends(require_roles(*OPS))):
    o = await db.reward_orders.find_one({"id": oid})
    if not o:
        raise HTTPException(404, "Order not found")
    scope_filter(user, o["brand_id"])
    new = body.get("status")
    if new not in NEXT.get(o["status"], ()):
        raise HTTPException(409, f"Cannot move order from '{o['status']}' to '{new}'")
    upd = {"status": new, "updated_at": iso()}
    if new == "dispatched":
        courier, tracking = str(body.get("courier") or "").strip(), str(body.get("tracking_id") or "").strip()
        if not courier or not tracking:
            raise HTTPException(400, "Courier and tracking number are required to dispatch")
        upd.update(courier=courier, tracking_id=tracking)
    if new == "cancelled":
        upd["cancel_reason"] = str(body.get("reason") or "")[:200]
    res = await db.reward_orders.update_one({"id": oid, "status": o["status"]},
                                            {"$set": upd, "$push": {"history": {"status": new, "at": iso(), "by": user["email"]}}})
    if res.modified_count == 0:
        raise HTTPException(409, "Order was updated by someone else; refresh and try again")
    if new == "cancelled":
        await db.rewards.update_one({"id": o["reward_id"]}, {"$inc": {"stock": 1}})
        await db.ledger_entries.insert_one({"id": gen_id(), "customer_id": o["customer_id"], "brand_id": o["brand_id"],
            "type": "redeem_release", "points": o["points"], "ref_type": "order", "ref_id": oid,
            "reason": "Order cancelled - points refunded", "demo": o.get("demo", False), "at": iso()})
    elif new == "delivered":
        await db.ledger_entries.insert_one({"id": gen_id(), "customer_id": o["customer_id"], "brand_id": o["brand_id"],
            "type": "redeem_complete", "points": 0, "ref_type": "order", "ref_id": oid, "reason": "Order delivered",
            "demo": o.get("demo", False), "at": iso()})
    await audit(user, f"order.{new}", "reward_order", oid)
    key = {"dispatched": "order_dispatched", "delivered": "order_delivered", "cancelled": "order_failed"}[new]
    if True:
        _spawn(B.notify(o["phone"], key, _test=bool(o.get("demo")), order_id=o["order_no"], product_name=o["product_name"], points_required=o["points"],
                        courier=upd.get("courier"), tracking_id=upd.get("tracking_id")))
    return clean(await db.reward_orders.find_one({"id": oid}))


# ---------------- reminder cron ----------------
@router.post("/cron/wa-reminders")
async def cron_reminders(request: Request):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    auth = request.headers.get("Authorization", "")
    secret = os.environ.get("WEBHOOK_CRON_SECRET", "")
    if not secret or not auth.startswith("Bearer ") or not hmac.compare_digest(auth[7:], secret):
        raise HTTPException(401, "Unauthorized")
    run_id = request.headers.get("X-Webhook-Id") or gen_id()
    try:
        await db.cron_runs.insert_one({"_id": run_id, "name": "wa-reminders", "at": iso()})
    except Exception:
        return {"ok": True, "duplicate": True}
    _spawn(B.run_reminders())
    return {"ok": True}
