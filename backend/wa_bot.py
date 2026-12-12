"""Beauty Club WhatsApp bot engine: deterministic state machine over Karix, ledger, rewards and RazorpayX."""
import os
import re
import asyncio
import logging
import secrets as pysecrets
from datetime import datetime, timedelta
from json import dumps as _jd
from core import db, gen_id, iso, now_utc, IST
import providers as P
import wa_texts as W
from routes_loyalty import credit_token, brand_balances, post_ledger

log = logging.getLogger("wa_bot")
TOKEN_RE = re.compile(r"(?:^|\s|=)(?:CLAIM\s+)?((?:QR|DEMO)-[A-Za-z0-9\-]{4,})", re.I)
NAME_RE = re.compile(r"^[^\d@#$%^*_=+<>{}\[\]|\\/~`]{2,60}$")
PIN_RE = re.compile(r"^[1-9][0-9]{5}$")
UPI_RE = re.compile(r"^[a-zA-Z0-9.\-_]{2,256}@[a-zA-Z][a-zA-Z0-9]{1,63}$")
REG_STATES = ("LANG", "WELCOME", "REG_NAME", "REG_SALON", "REG_PIN", "REG_TNC")
ADDR_STEPS = [("ADDR_HOUSE", "house_no", "addr_house"), ("ADDR_AREA", "area", "addr_area"),
              ("ADDR_CITY", "city", "addr_city"), ("ADDR_STATE", "state", "addr_state"),
              ("ADDR_PIN", "pincode", "addr_pincode"), ("ADDR_LANDMARK", "landmark", "addr_landmark")]
GREETINGS = {"HI", "HELLO", "HEY", "MENU", "START", "NAMASTE", "HII", "HELO"}
_locks: dict = {}

BOT_DEFAULTS = {
    "id": "wa_bot", "enabled": True, "sender_number": "918076181988", "brand_id": "brownsugar",
    "support_number": "+91 80761 81988", "support_hours": "Mon–Sat, 10 AM – 6 PM", "support_email": "support@sugarcosmetics.com",
    "tnc_link": "https://in.sugarcosmetics.com/pages/terms-and-conditions", "delivery_days": 7,
    "scan_limit_per_day": 25, "upi_limit_rupees": 5000, "upi_lock_hours": 24, "maintenance_mode": False,
    "maintenance_minutes": 30, "upi_enabled": False, "display_brand_name": "Brown Sugar",
    "coupon_enabled": True, "coupon_offer_text": "Show this code at your distributor to avail the current Brown Sugar offer.",
    "coupon_valid_days": 30, "coupon_prefix": "BS", "public_app_url": "", "non_serviceable_pincodes": [], "inactivity_minutes": 15, "reg_reminder_hours": 2,
}


async def bot_settings() -> dict:
    s = await db.settings.find_one({"id": "wa_bot"})
    if not s:
        s = {**BOT_DEFAULTS, "webhook_token": pysecrets.token_urlsafe(24), "created_at": iso()}
        await db.settings.insert_one(dict(s))
    for k, v in BOT_DEFAULTS.items():
        s.setdefault(k, v)
    s.pop("_id", None)
    return s


def norm_phone(p: str) -> str:
    d = re.sub(r"\D", "", p or "")
    if len(d) == 10:
        d = "91" + d
    return "+" + d


def phone_q(phone: str) -> dict:
    """Match a member whether their number was stored as +91XXXXXXXXXX, 91XXXXXXXXXX or XXXXXXXXXX."""
    return {"phone": {"$in": [phone, phone.lstrip("+"), phone[-10:]]}}


def fmt_date(v) -> str:
    try:
        dt = datetime.fromisoformat(v) if isinstance(v, str) else v
        return dt.astimezone(IST).strftime("%d %b %Y")
    except Exception:
        return str(v or "")


class _Safe(dict):
    def __missing__(self, k):
        return "{" + k + "}"


class Ctx:
    def __init__(self, phone, test, channel="whatsapp", base=""):
        self.phone, self.test, self.out, self.channel, self.base = phone, test, [], channel, base

    @property
    def lang(self):
        return self.session.get("lang") or (self.customer or {}).get("language") or "en"

    def label(self, bid):
        return W.LABELS[bid].get(self.lang) or W.LABELS[bid]["en"]

    def render(self, key, **v):
        tpl = self.overrides.get((key, self.lang)) or W.T[key].get(self.lang) or W.T[key]["en"]
        base = {"brand": self.brand_name, "support_number": self.s["support_number"], "support_hours": self.s["support_hours"],
                "support_email": self.s["support_email"], "tnc_link": self.s["tnc_link"],
                "name": (self.customer or {}).get("name") or self.session.get("data", {}).get("name", "")}
        return tpl.format_map(_Safe({**base, **{k: ("" if x is None else x) for k, x in v.items()}}))

    def say(self, key, buttons=None, lst=None, **v):
        btns = W.BUTTONS.get(key, []) if buttons is None else buttons
        if self.channel == "whatsapp":
            btns, lst = [], None
        msg = {"key": key, "text": self.render(key, **v), "buttons": [{"id": b, "title": self.label(b)} for b in btns]}
        if lst:
            msg["buttons"], msg["list"] = [], lst
        self.out.append(msg)

    def raw(self, text):
        self.out.append({"key": "system_note", "text": text, "buttons": []})


async def _load(phone, test, channel="whatsapp", base="") -> Ctx:
    c = Ctx(phone, test, channel, base)
    c.s = await bot_settings()
    c.program = await db.settings.find_one({"id": "program"}) or {}
    b = await db.brands.find_one({"id": c.s["brand_id"]}) or {}
    c.brand_name = c.s.get("display_brand_name") or b.get("name", "SUGAR")
    c.customer = await db.customers.find_one(phone_q(phone))
    c.session = await db.wa_sessions.find_one({"phone": phone}) or {"phone": phone, "state": None, "data": {}}
    c.session.setdefault("data", {})
    c.overrides = {(o["key"], o["lang"]): o["text"] async for o in db.wa_templates.find({})}
    return c


def registered(c) -> bool:
    return bool(c.customer) and c.customer.get("registration_status", "complete") == "complete"


def set_state(c, state, **data):
    c.session["state"] = state
    c.session["data"].update(data)


async def balance(c) -> int:
    if not c.customer:
        return 0
    return (await brand_balances(c.customer["id"])).get(c.s["brand_id"], 0)


def rupees(paise) -> str:
    return f"{paise / 100:.2f}".rstrip("0").rstrip(".")


# ---------------- menus ----------------
def say_lang_list(c, key="lang_select"):
    c.say(key, lst={"button": "Language", "title": "Language", "rows": [{"id": f"lang_{k}", "title": v} for k, v in W.LANGS.items()]})


def say_menu(c):
    c.say("main_menu", lst={"button": c.label("menu_list"), "title": "Beauty Club",
                            "rows": [{"id": b, "title": c.label(b)} for b in ("btn_balance", "btn_redeem", "btn_change_lang", "btn_help")]})


async def say_balance(c):
    bal = await balance(c)
    if bal <= 0:
        c.say("balance_zero")
    else:
        c.say("balance", balance=bal, amount=rupees(bal * c.program.get("points_to_paise", 25)))


async def say_catalogue(c):
    bal = await balance(c)
    items = await db.rewards.find({"brand_id": c.s["brand_id"], "active": True}).sort("points_required", 1).to_list(10)
    if not items:
        c.say("cat_empty", buttons=["btn_menu"])
        set_state(c, None)
        return
    lines = "\n".join(f"{i}. {r['name']} – {r['points_required']} pts" for i, r in enumerate(items, 1))
    c.say("cat_list", balance=bal, product_lines=lines,
          lst={"button": c.label("btn_select_product"), "title": "Rewards",
               "rows": [{"id": f"prod_{r['id']}", "title": r["name"], "description": f"{r['points_required']} pts"} for r in items]})
    set_state(c, "CAT")


# ---------------- registration ----------------
async def reprompt_registration(c):
    st = c.session.get("state")
    d = c.session["data"]
    if st == "REG_SALON":
        c.say("ask_salon", name=d.get("name"))
    elif st == "REG_PIN":
        c.say("ask_pincode")
    elif st == "REG_TNC":
        c.say("tnc")
    elif st == "LANG" or not c.session.get("lang"):
        say_lang_list(c)
        set_state(c, "LANG")
    else:
        c.say("ask_name")
        set_state(c, "REG_NAME")


async def complete_registration(c):
    d = c.session["data"]
    fields = {"name": d["name"], "salon_name": d["salon_name"], "pincode": d["pincode"], "language": c.lang,
              "registration_status": "complete", "consent": True, "tnc_accepted_at": iso(),
              "joined_via": {"channel": "whatsapp", "brand_id": c.s["brand_id"]}}
    if c.customer:
        await db.customers.update_one({"id": c.customer["id"]}, {"$set": fields, "$addToSet": {"brands": c.s["brand_id"]}})
        c.customer.update(fields)
    else:
        c.customer = {"id": gen_id(), "phone": c.phone, "wa_id": c.phone.lstrip("+"), "city": None, "state": None,
                      "marketing_opt_in": False, "demo": c.test, "brands": [c.s["brand_id"]], "created_at": iso(), **fields}
        await db.customers.insert_one(dict(c.customer))
    c.say("reg_success", name=d["name"], salon_name=d["salon_name"])
    set_state(c, None)
    pending = c.session.pop("pending_token", None)
    if pending:
        await do_scan(c, pending)
    else:
        say_menu(c)


async def handle_registration(c, t, bid):
    st = c.session.get("state")
    if st == "LANG":
        say_lang_list(c)
    elif st == "WELCOME":
        if bid in ("btn_start_reg", "btn_resume"):
            c.say("ask_name")
            set_state(c, "REG_NAME")
        else:
            c.say("welcome_new")
    elif st == "REG_NAME":
        name = " ".join(t.split())
        if not NAME_RE.match(name):
            c.say("invalid_name")
        else:
            set_state(c, "REG_SALON", name=name.title())
            c.say("ask_salon", name=name.title())
    elif st == "REG_SALON":
        salon = " ".join(t.split())
        if len(salon) < 2 or len(salon) > 80:
            c.say("ask_salon", name=c.session["data"].get("name"))
        else:
            set_state(c, "REG_PIN", salon_name=salon)
            c.say("ask_pincode")
    elif st == "REG_PIN":
        if not PIN_RE.match(t):
            c.say("invalid_pincode")
        else:
            set_state(c, "REG_TNC", pincode=t)
            c.say("tnc")
    elif st == "REG_TNC":
        if bid == "btn_agree" or t.upper() in ("I AGREE", "AGREE", "YES"):
            await complete_registration(c)
        else:
            c.say("tnc")


# ---------------- scan ----------------
async def do_scan(c, token):
    try:
        t = await db.qr_tokens.find_one({"token": token})
        await db.scan_attempts.insert_one({"id": gen_id(), "token": token, "channel": "whatsapp", "phone": c.phone,
                                           "result": "lookup" if t else "not_found", "at": iso()})
        if not t:
            return c.say("qr_invalid", buttons=["btn_menu"])
        if c.test and not t.get("demo"):
            return c.raw("Test chat only accepts DEMO QR codes, so real printed codes are never used up by a test.")
        if t["status"] in ("expired", "revoked"):
            return c.say("qr_expired", buttons=["btn_menu"])
        if t["status"] in ("inactive", "draft"):
            return c.say("qr_inactive", buttons=["btn_menu"])
        if t["status"] == "claimed":
            if t.get("claimed_by") == c.customer["id"]:
                return c.say("qr_used_self", buttons=["btn_menu"], date=fmt_date(t.get("claimed_at")))
            return c.say("qr_used_other", buttons=["btn_menu"])
        limit = int(c.s["scan_limit_per_day"])
        since = iso(now_utc() - timedelta(days=1))
        recent = await db.qr_claims.find({"customer_id": c.customer["id"], "at": {"$gte": since}}).sort("at", 1).to_list(None)
        if len(recent) >= limit:
            nxt = datetime.fromisoformat(recent[0]["at"]) + timedelta(days=1)
            return c.say("scan_limit", buttons=["btn_menu"], limit=limit, period=W.PERIOD_WORDS["day"][c.lang], date=fmt_date(nxt))
        if t["brand_id"] not in (c.customer.get("brands") or []):
            await db.customers.update_one({"id": c.customer["id"]}, {"$addToSet": {"brands": t["brand_id"]}})
        receipt = await credit_token(t, c.customer)
        if receipt is None:
            fresh = await db.qr_tokens.find_one({"token": token})
            if fresh and fresh.get("claimed_by") == c.customer["id"]:
                return c.say("qr_used_self", buttons=["btn_menu"], date=fmt_date(fresh.get("claimed_at")))
            return c.say("qr_used_other", buttons=["btn_menu"])
        c.say("scan_ok", points=receipt["total_points"], balance=await balance(c))
        return True
    except Exception as e:
        log.exception("scan failed: %s", e)
        c.say("scan_error", buttons=["btn_menu"])


# ---------------- UPI redemption ----------------
def _month_start():
    n = now_utc().astimezone(IST)
    return n.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def upi_room_paise(c) -> int:
    start = iso(_month_start())
    agg = await db.payouts.aggregate([{"$match": {"customer_id": c.customer["id"], "provider": "razorpayx", "created_at": {"$gte": start},
                                                  "status": {"$in": ["processing", "queued", "succeeded"]}}},
                                      {"$group": {"_id": None, "s": {"$sum": "$amount_paise"}}}]).to_list(1)
    used = agg[0]["s"] if agg else 0
    return int(c.s["upi_limit_rupees"]) * 100 - used


async def start_upi(c):
    locked = c.customer.get("upi_locked_until")
    if locked and locked > iso():
        hours = max(1, int((datetime.fromisoformat(locked) - now_utc()).total_seconds() // 3600) + 1)
        return c.say("upi_locked", buttons=["btn_product", "btn_menu"], hours=hours)
    if not (c.s.get("upi_enabled") and P.rzp_configured()):
        return c.say("redeem_unavailable", buttons=["btn_product", "btn_menu"])
    bal, mn, ppp = await balance(c), c.program.get("min_redeem_points", 100), c.program.get("points_to_paise", 25)
    if bal < mn:
        return c.say("redeem_min", buttons=["btn_menu"], min_points=mn, balance=bal)
    room = await upi_room_paise(c)
    if room < mn * ppp:
        nxt = (_month_start() + timedelta(days=32)).replace(day=1)
        return c.say("upi_limit", buttons=["btn_product", "btn_menu"], limit=c.s["upi_limit_rupees"],
                     period=W.PERIOD_WORDS["month"][c.lang], date=fmt_date(nxt))
    mx = min(bal, c.program.get("max_redeem_points", 100000), c.program.get("daily_redeem_cap_points", 10 ** 9), room // ppp)
    set_state(c, "UPI_POINTS", min_points=mn, max_points=mx)
    c.say("upi_ask_points", buttons=["btn_cancel"], min_points=mn, max_points=mx, rate=rupees(ppp))


async def handle_upi(c, t, bid):
    st, d = c.session["state"], c.session["data"]
    ppp = c.program.get("points_to_paise", 25)
    if bid == "btn_cancel":
        set_state(c, None)
        return c.say("redeem_cancelled", buttons=["btn_menu"])
    if bid == "btn_reenter_upi" and d.get("amount_paise"):
        set_state(c, "UPI_ID")
        return c.say("upi_ask_id", buttons=["btn_cancel"], amount=rupees(d["amount_paise"]))
    if st == "UPI_POINTS":
        if not t.isdigit() or not (d["min_points"] <= int(t) <= d["max_points"]):
            return c.say("upi_invalid_points", buttons=["btn_cancel"], min_points=d["min_points"], max_points=d["max_points"])
        pts = int(t)
        set_state(c, "UPI_ID", points=pts, amount_paise=pts * ppp)
        return c.say("upi_ask_id", buttons=["btn_cancel"], amount=rupees(pts * ppp))
    if st == "UPI_ID":
        vpa = t.strip()
        if not UPI_RE.match(vpa):
            return c.say("upi_bad_format", buttons=["btn_cancel"])
        if c.test and not P.rzp_test_mode():
            set_state(c, "UPI_CONFIRM", upi=vpa, upi_name="(not verified in test chat)")
            c.raw("Test chat: UPI ID is not verified with RazorpayX here (no fee is charged).")
            return c.say("upi_confirm", upi_id=vpa, upi_holder_name=d.get("upi_name") or "—", points=d["points"], amount=rupees(d["amount_paise"]))
        c.say("upi_validating", buttons=[])
        try:
            v = await P.rzp_validate_vpa(vpa, c.customer.get("name"), c.phone, c.customer["id"])
        except Exception as e:
            log.warning("vpa validation unavailable: %s", e)
            set_state(c, None)
            return c.say("redeem_unavailable", buttons=["btn_menu"])
        if not v["valid"]:
            attempts = c.customer.get("upi_failed_attempts", 0) + 1
            upd = {"upi_failed_attempts": attempts}
            if attempts >= 3:
                upd = {"upi_failed_attempts": 0, "upi_locked_until": iso(now_utc() + timedelta(hours=int(c.s["upi_lock_hours"])))}
                await db.customers.update_one({"id": c.customer["id"]}, {"$set": upd})
                set_state(c, None)
                return c.say("upi_locked", buttons=["btn_product", "btn_menu"], hours=c.s["upi_lock_hours"])
            await db.customers.update_one({"id": c.customer["id"]}, {"$set": upd})
            return c.say("upi_not_verified", attempt=attempts)
        await db.customers.update_one({"id": c.customer["id"]}, {"$set": {"upi_failed_attempts": 0}})
        set_state(c, "UPI_CONFIRM", upi=vpa, upi_name=v.get("name") or "")
        return c.say("upi_confirm", upi_id=vpa, upi_holder_name=v.get("name") or "—", points=d["points"], amount=rupees(d["amount_paise"]))
    if st == "UPI_CONFIRM":
        if bid == "btn_change_upi":
            set_state(c, "UPI_ID")
            return c.say("upi_ask_id", buttons=["btn_cancel"], amount=rupees(d["amount_paise"]))
        if bid != "btn_confirm":
            return c.say("upi_confirm", upi_id=d["upi"], upi_holder_name=d.get("upi_name") or "—", points=d["points"], amount=rupees(d["amount_paise"]))
        set_state(c, None)
        if c.test and not P.rzp_test_mode():
            c.raw("Test chat: no money is sent from the admin test chat while RazorpayX uses LIVE keys.")
            return say_menu(c)
        await place_payout(c, d)


async def place_payout(c, d):
    if not (c.s.get("upi_enabled") and P.rzp_configured()) or await balance(c) < d["points"] or await upi_room_paise(c) < d["amount_paise"]:
        return c.say("redeem_unavailable", buttons=["btn_menu"])
    rid, pid = gen_id(), gen_id()
    bid = c.s["brand_id"]
    await post_ledger(c.customer["id"], bid, "redeem_reserve", -d["points"], "redemption", rid, "UPI redemption reserve")
    await db.redemptions.insert_one({"id": rid, "customer_id": c.customer["id"], "brand_id": bid, "points": d["points"],
                                     "amount_paise": d["amount_paise"], "upi": d["upi"], "status": "processing",
                                     "channel": "whatsapp", "demo": False, "created_at": iso()})
    await db.payouts.insert_one({"id": pid, "redemption_id": rid, "customer_id": c.customer["id"], "brand_id": bid,
                                 "amount_paise": d["amount_paise"], "points": d["points"], "upi": d["upi"], "status": "processing",
                                 "utr": None, "idempotency_key": rid, "provider": "razorpayx", "source": "whatsapp",
                                 "phone": c.phone, "demo": c.test, "test": c.test, "created_at": iso()})
    c.say("upi_processing", buttons=[], amount=rupees(d["amount_paise"]))
    try:
        r = await P.rzp_create_payout(d["amount_paise"], d["upi"], d.get("upi_name") or c.customer.get("name"), c.phone, c.customer["id"], rid)
        await db.payouts.update_one({"id": pid}, {"$set": {"provider_payout_id": r.get("id"), "provider_status": r.get("status")}})
        if r.get("status") == "processed":
            await finalize_payout(pid, "succeeded", r.get("utr"))
        elif r.get("status") in ("rejected", "failed", "cancelled", "reversed"):
            await finalize_payout(pid, "failed")
    except Exception as e:
        log.warning("payout create failed: %s", e)
        clear_reject = isinstance(e, P.ProviderError) and e.status and 400 <= e.status < 500
        await db.payouts.update_one({"id": pid}, {"$set": {"provider_error": str(e)[:300], **({} if clear_reject else {"status": "unknown"})}})
        if clear_reject:
            await finalize_payout(pid, "failed")


async def finalize_payout(pid: str, outcome: str, utr: str = None, notify_member: bool = True) -> bool:
    """Single terminal transition for a payout (webhook, reconcile or API). Returns False if already terminal."""
    p = await db.payouts.find_one_and_update({"id": pid, "status": {"$nin": ["succeeded", "failed", "reversed"]}},
                                             {"$set": {"status": outcome, "finalized_at": iso(),
                                                       **({"utr": utr or ("UTR" + gen_id()[:10].upper())} if outcome == "succeeded" else {})}})
    if not p:
        return False
    red = await db.redemptions.find_one({"id": p["redemption_id"]})
    await db.redemptions.update_one({"id": p["redemption_id"]}, {"$set": {"status": outcome}})
    if outcome == "succeeded":
        await db.ledger_entries.insert_one({"id": gen_id(), "customer_id": p["customer_id"], "brand_id": p["brand_id"],
            "type": "redeem_complete", "points": 0, "ref_type": "redemption", "ref_id": p["redemption_id"],
            "reason": "Payout succeeded", "demo": False, "at": iso()})
    else:
        await db.ledger_entries.insert_one({"id": gen_id(), "customer_id": p["customer_id"], "brand_id": p["brand_id"],
            "type": "redeem_release", "points": red["points"], "ref_type": "redemption", "ref_id": p["redemption_id"],
            "reason": "Payout failed - points released", "demo": False, "at": iso()})
    if notify_member and p.get("source") == "whatsapp":
        fresh = await db.payouts.find_one({"id": pid})
        bal = (await brand_balances(p["customer_id"])).get(p["brand_id"], 0)
        if outcome == "succeeded":
            await notify(p["phone"], "upi_success", _test=p.get("test", False), amount=rupees(p["amount_paise"]), upi_id=p["upi"], txn_id=fresh.get("utr"), balance=bal)
        else:
            await notify(p["phone"], "upi_failed", _test=p.get("test", False), amount=rupees(p["amount_paise"]), points=red["points"])
    return True


# ---------------- product orders ----------------
async def handle_product(c, t, bid):
    st, d = c.session["state"], c.session["data"]
    if bid and bid.startswith("prod_"):
        r = await db.rewards.find_one({"id": bid[5:], "active": True})
        if not r:
            return await say_catalogue(c)
        set_state(c, "PRODUCT", reward_id=r["id"])
        return c.say("product_detail", product_name=r["name"], product_description=r.get("description", ""), points_required=r["points_required"])
    if bid in ("btn_back_list", "btn_view_other", "btn_view_products"):
        return await say_catalogue(c)
    if st == "CAT":
        return await say_catalogue(c)
    r = await db.rewards.find_one({"id": d.get("reward_id")})
    if not r:
        return await say_catalogue(c)
    if st == "PRODUCT":
        if bid != "btn_order_this":
            return c.say("product_detail", product_name=r["name"], product_description=r.get("description", ""), points_required=r["points_required"])
        if r.get("stock", 0) <= 0:
            set_state(c, "CAT")
            return c.say("product_oos", product_name=r["name"])
        bal = await balance(c)
        if bal < r["points_required"]:
            set_state(c, "CAT")
            return c.say("product_insufficient", product_name=r["name"], points_required=r["points_required"], balance=bal, shortfall=r["points_required"] - bal)
        set_state(c, "ADDR_HOUSE", address={})
        return c.say("addr_house", buttons=["btn_cancel"])
    if bid == "btn_cancel":
        set_state(c, None)
        return c.say("order_cancelled_user", buttons=["btn_menu"])
    for i, (state, field, key) in enumerate(ADDR_STEPS):
        if st != state:
            continue
        val = " ".join(t.split())
        if field == "pincode" and (not PIN_RE.match(val) or val in (c.s.get("non_serviceable_pincodes") or [])):
            return c.say("addr_bad_pincode", buttons=["btn_cancel"])
        if field == "landmark" and val.upper() == "SKIP":
            val = "—"
        if field != "landmark" and len(val) < 2 or len(val) > 120:
            return c.say(key, buttons=["btn_cancel"])
        d.setdefault("address", {})[field] = val
        if i + 1 < len(ADDR_STEPS):
            set_state(c, ADDR_STEPS[i + 1][0])
            return c.say(ADDR_STEPS[i + 1][2], buttons=["btn_cancel"])
        set_state(c, "ORDER_CONFIRM")
        return c.say("order_confirm", product_name=r["name"], points_required=r["points_required"], **d["address"])
    if st == "ORDER_CONFIRM":
        if bid == "btn_edit_address":
            set_state(c, "ADDR_HOUSE", address={})
            return c.say("addr_house", buttons=["btn_cancel"])
        if bid != "btn_confirm_order":
            return c.say("order_confirm", product_name=r["name"], points_required=r["points_required"], **d["address"])
        await place_order(c, r, d["address"])


async def place_order(c, r, address):
    set_state(c, None)
    if await balance(c) < r["points_required"]:
        bal = await balance(c)
        return c.say("product_insufficient", product_name=r["name"], points_required=r["points_required"], balance=bal, shortfall=r["points_required"] - bal)
    got = await db.rewards.find_one_and_update({"id": r["id"], "stock": {"$gt": 0}, "active": True}, {"$inc": {"stock": -1}})
    if not got:
        return c.say("product_oos", product_name=r["name"])
    oid = gen_id()
    order_no = "BC" + now_utc().strftime("%y%m%d") + str(pysecrets.randbelow(10 ** 5)).zfill(5)
    await post_ledger(c.customer["id"], r["brand_id"], "redeem_reserve", -r["points_required"], "order", oid, f"Reward order: {r['name']}", demo=c.test)
    await db.reward_orders.insert_one({"id": oid, "order_no": order_no, "customer_id": c.customer["id"], "phone": c.phone,
                                       "customer_name": c.customer.get("name"), "brand_id": r["brand_id"], "reward_id": r["id"],
                                       "product_name": r["name"], "points": r["points_required"], "address": address,
                                       "status": "placed", "demo": c.test, "history": [{"status": "placed", "at": iso()}], "created_at": iso()})
    c.say("order_placed", buttons=["btn_menu"], order_id=order_no, product_name=r["name"], points_required=r["points_required"],
          balance=await balance(c), delivery_days=c.s["delivery_days"])


# ---------------- router ----------------
async def route(c, kind, text, bid):
    t = (text or "").strip()
    up = t.upper()
    if kind not in ("text", "button", "open"):
        return c.say("non_text")
    if up in ("STOP", "UNSUBSCRIBE"):
        c.session["opted_out"] = True
        if c.customer:
            await db.customers.update_one({"id": c.customer["id"]}, {"$set": {"marketing_opt_in": False, "wa_opted_out": True}})
        return c.say("opted_out")
    if c.session.get("opted_out"):
        if up != "START":
            return
        c.session["opted_out"] = False
        if c.customer:
            await db.customers.update_one({"id": c.customer["id"]}, {"$set": {"wa_opted_out": False}})
        if registered(c):
            c.say("welcome_back")
            set_state(c, None)
            return say_menu(c)
        if c.session.get("state") in REG_STATES:
            return await reprompt_registration(c)
    if c.s.get("maintenance_mode"):
        return c.say("maintenance", minutes=c.s["maintenance_minutes"])
    if c.customer and c.customer.get("status") == "blocked":
        return c.say("blocked")
    if c.channel == "whatsapp":
        return await wa_first_touch(c, kind, t)
    if kind == "open":
        return await web_open(c)
    if (c.session.get("state") or "").startswith("PROF_") and not (bid or "").startswith(("lang_", "btn_menu")):
        return await handle_profile(c, t, bid)
    if bid and bid.startswith("lang_") and bid[5:] in W.LANGS:
        c.session["lang"] = bid[5:]
        if registered(c):
            await db.customers.update_one({"id": c.customer["id"]}, {"$set": {"language": bid[5:]}})
            await db.customers.update_one({"id": c.customer["id"]}, {"$set": {"language_chosen": True}})
            c.customer["language_chosen"] = True
            c.say("language_changed", language=W.LANGS[bid[5:]])
            set_state(c, None)
            if c.channel == "web" and await start_profile(c):
                return
            return say_menu(c)
        set_state(c, "WELCOME")
        c.say("welcome_new", buttons=[] if c.session.get("pending_token") else None)
        if c.session.get("pending_token"):
            c.say("scan_before_reg", buttons=["btn_start_reg"])
        return
    m = TOKEN_RE.search(t) if kind == "text" else None
    if m:
        if not registered(c):
            c.session["pending_token"] = m.group(1)
            if not c.session.get("lang"):
                set_state(c, "LANG")
                return say_lang_list(c)
            return c.say("scan_before_reg")
        set_state(c, None)
        return await do_scan(c, m.group(1))
    if not registered(c):
        if bid == "btn_resume" and c.session.get("state") in REG_STATES:
            return await reprompt_registration(c)
        if c.session.get("state") in REG_STATES:
            return await handle_registration(c, t, bid)
        set_state(c, "LANG")
        return say_lang_list(c)
    if bid == "btn_menu" or up in GREETINGS:
        if up in GREETINGS:
            c.say("welcome_back")
        set_state(c, None)
        return say_menu(c)
    if bid in ("btn_balance", "btn_redeem", "btn_change_lang", "btn_help", "btn_back"):
        set_state(c, None)
        if bid == "btn_balance":
            return await say_balance(c)
        if bid == "btn_change_lang":
            return say_lang_list(c, "change_language")
        if bid == "btn_help":
            return c.say("help")
        if bid == "btn_back":
            return say_menu(c)
        bal = await balance(c)
        if bal <= 0:
            return c.say("balance_zero")
        return c.say("redeem_choose", balance=bal)
    if bid == "btn_upi":
        return await start_upi(c)
    if bid == "btn_product" or (bid or "").startswith("prod_"):
        if bid == "btn_product":
            return await say_catalogue(c)
        return await handle_product(c, t, bid)
    st = c.session.get("state") or ""
    if st.startswith("UPI_"):
        return await handle_upi(c, t, bid)
    if st in ("CAT", "PRODUCT", "ORDER_CONFIRM") or st.startswith("ADDR_"):
        return await handle_product(c, t, bid)
    if c.channel == "web" and len(t) >= 2:
        return await ai_answer(c, t)
    c.say("unrecognised", buttons=[], lst=None)
    say_menu(c)


# ---------------- WhatsApp first touch -> agent hand-off ----------------
async def wa_first_touch(c, kind, t):
    if not c.customer:
        name = " ".join((c.session.pop("wa_profile_name", None) or "").split())[:60] or "Beauty Club Member"
        c.customer = {"id": gen_id(), "phone": c.phone, "wa_id": c.phone.lstrip("+"), "name": name, "city": None, "state": None,
                      "language": "en", "registration_status": "complete", "profile_status": "pending", "consent": True,
                      "marketing_opt_in": False, "demo": c.test, "brands": [c.s["brand_id"]], "created_at": iso(),
                      "joined_via": {"channel": "whatsapp", "brand_id": c.s["brand_id"]}}
        await db.customers.insert_one(dict(c.customer))
        c.say("wa_registered", mobile=c.phone)
    m = TOKEN_RE.search(t) if kind == "text" else None
    if m and await do_scan(c, m.group(1)) and c.s.get("coupon_enabled"):
        await issue_coupon(c, m.group(1))
    await say_continue(c)


async def issue_coupon(c, token):
    days = int(c.s.get("coupon_valid_days") or 30)
    code = f"{c.s.get('coupon_prefix') or 'BC'}-{pysecrets.token_hex(3).upper()}"
    exp = now_utc() + timedelta(days=days)
    await db.coupons.insert_one({"id": gen_id(), "code": code, "customer_id": c.customer["id"], "phone": c.phone,
                                 "brand_id": c.s["brand_id"], "qr_token": token, "offer": c.s["coupon_offer_text"],
                                 "status": "issued", "expires_at": iso(exp), "demo": c.test, "created_at": iso()})
    c.say("coupon", code=code, offer=c.s["coupon_offer_text"], date=fmt_date(exp))


async def say_continue(c):
    tok = pysecrets.token_urlsafe(24)
    await db.agent_links.insert_one({"token": tok, "customer_id": c.customer["id"], "phone": c.phone, "test": c.test,
                                     "expires_at": iso(now_utc() + timedelta(days=30)), "created_at": iso()})
    base = (c.s.get("public_app_url") or c.base or "").rstrip("/")
    url = f"{base}/club/{tok}"
    c.out.append({"key": "continue_link", "text": c.render("continue_link"), "buttons": [],
                  "cta": {"label": c.label("btn_open_club"), "url": url}})


# ---------------- agent (web) ----------------
async def web_open(c):
    if not c.customer.get("language_chosen"):
        return say_lang_list(c)
    c.say("welcome_back")
    if not await start_profile(c):
        say_menu(c)


async def start_profile(c) -> bool:
    if c.customer.get("profile_status") != "pending" or c.customer.get("profile_asked"):
        return False
    await db.customers.update_one({"id": c.customer["id"]}, {"$set": {"profile_asked": True}})
    c.say("profile_intro", buttons=[])
    c.say("ask_salon", buttons=["btn_skip"], name=c.customer.get("name"))
    set_state(c, "PROF_SALON")
    return True


async def handle_profile(c, t, bid):
    st, d = c.session["state"], c.session["data"]
    if bid == "btn_skip":
        set_state(c, None)
        return say_menu(c)
    if st == "PROF_SALON":
        if not 2 <= len(t) <= 80:
            return c.say("ask_salon", buttons=["btn_skip"], name=c.customer.get("name"))
        set_state(c, "PROF_PIN", salon_name=" ".join(t.split()))
        return c.say("ask_pincode", buttons=["btn_skip"])
    if st == "PROF_PIN":
        if not PIN_RE.match(t):
            return c.say("invalid_pincode", buttons=["btn_skip"])
        set_state(c, "PROF_TNC", pincode=t)
        return c.say("tnc")
    if st == "PROF_TNC":
        if bid != "btn_agree":
            return c.say("tnc")
        await db.customers.update_one({"id": c.customer["id"]}, {"$set": {"salon_name": d.get("salon_name"), "pincode": d.get("pincode"),
                                                                           "profile_status": "complete", "tnc_accepted_at": iso()}})
        set_state(c, None)
        c.say("profile_done", buttons=[])
        say_menu(c)


async def ai_answer(c, question):
    """Free-text questions answered by AI strictly from this program's data."""
    from emergentintegrations.llm.chat import LlmChat, UserMessage
    hour_ago = iso(now_utc() - timedelta(hours=1))
    if await db.wa_messages.count_documents({"phone": c.phone, "key": "ai_answer", "at": {"$gte": hour_ago}}) >= 20:
        c.say("unrecognised", buttons=[])
        return say_menu(c)
    p = c.program
    bal = await balance(c)
    rewards = await db.rewards.find({"brand_id": c.s["brand_id"], "active": True}, {"_id": 0, "name": 1, "points_required": 1, "stock": 1, "description": 1}).to_list(20)
    orders = await db.reward_orders.find({"customer_id": c.customer["id"]}, {"_id": 0, "order_no": 1, "product_name": 1, "status": 1, "courier": 1, "tracking_id": 1, "created_at": 1}).sort("created_at", -1).to_list(5)
    pays = await db.payouts.find({"customer_id": c.customer["id"]}, {"_id": 0, "amount_paise": 1, "status": 1, "utr": 1, "created_at": 1}).sort("created_at", -1).to_list(5)
    scans = await db.qr_claims.count_documents({"customer_id": c.customer["id"]})
    coupons = await db.coupons.find({"customer_id": c.customer["id"]}, {"_id": 0, "code": 1, "offer": 1, "expires_at": 1, "status": 1}).sort("created_at", -1).to_list(5)
    facts = {"program": f"Beauty Club by {c.brand_name}", "member_name": c.customer.get("name"), "points_balance": bal,
             "point_value_rupees": p.get("points_to_paise", 25) / 100, "min_redeem_points": p.get("min_redeem_points", 100),
             "upi_redemption_available": bool(c.s.get("upi_enabled")), "total_scans": scans, "rewards_catalogue": rewards,
             "recent_orders": orders, "recent_upi_payouts": pays, "coupons": coupons, "max_scans_per_day": c.s["scan_limit_per_day"],
             "delivery_days": c.s["delivery_days"], "support_number": c.s["support_number"], "support_hours": c.s["support_hours"],
             "support_email": c.s["support_email"], "terms_link": c.s["tnc_link"]}
    system = ("You are the Beauty Club assistant for " + c.brand_name + " salon partners. Answer ONLY from the JSON facts below; "
              "never invent offers, prices, dates or policies. If the facts don't cover it, say so briefly and give the support contact. "
              "Earn points by scanning the QR code inside each pack. Reply in " + W.LANGS[c.lang] + ", in at most 3 short sentences, "
              "plain text, no markdown tables. Tell the member to use the menu buttons to redeem, order or check balance.\nFACTS: "
              + _jd(facts, default=str, ensure_ascii=False))
    try:
        prev = await db.wa_messages.find({"phone": c.phone, "channel": "web", "text": {"$nin": [None, ""]}}).sort("at", -1).to_list(9)
        prev = [x for x in reversed(prev)][:-1]
        history = [{"role": "user" if x["direction"] == "in" else "assistant", "content": x["text"][:600]} for x in prev[-8:]]
        chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"club-{c.customer['id']}", system_message=system,
                       initial_messages=[{"role": "system", "content": system}, *history]).with_model("anthropic", "claude-sonnet-5-5")
        reply = await asyncio.wait_for(chat.send_message(UserMessage(text=question[:500])), 45)
        c.out.append({"key": "ai_answer", "text": str(reply).strip()[:1500], "buttons": [{"id": "btn_menu", "title": c.label("btn_menu")}]})
    except Exception as e:
        log.warning("ai answer failed: %s", e)
        c.say("unrecognised", buttons=[])
        say_menu(c)


async def log_msg(phone, direction, msg, status, test, mid=None, error=None, kind="text", channel="whatsapp"):
    await db.wa_messages.insert_one({"id": gen_id(), "phone": phone, "direction": direction, "key": msg.get("key"), "channel": channel,
                                     "text": msg.get("text"), "buttons": msg.get("buttons") or [], "list": msg.get("list"), "cta": msg.get("cta"),
                                     "kind": kind, "status": status, "mid": mid, "error": error, "test": test, "at": iso()})


async def send_out(phone, msg, test, channel="whatsapp"):
    s = await bot_settings()
    if channel == "web":
        return await log_msg(phone, "out", msg, "test" if test else "web", test, channel="web")
    if test:
        return await log_msg(phone, "out", msg, "test", True)
    if not (P.karix_configured() and s.get("enabled")):
        return await log_msg(phone, "out", msg, "not_sent", False, error="Karix not configured or bot disabled")
    try:
        r = await P.karix_send(phone.lstrip("+"), s["sender_number"], msg, gen_id()[:20])
        if not r["ok"] and msg.get("cta"):
            msg = {**msg, "cta": None, "text": f"{msg['text']}\n\n👉 {msg['cta']['url']}"}
            r = await P.karix_send(phone.lstrip("+"), s["sender_number"], msg, gen_id()[:20])
        await log_msg(phone, "out", msg, "sent" if r["ok"] else "failed", False, r.get("mid"), r.get("error"))
    except Exception as e:
        await log_msg(phone, "out", msg, "failed", False, error=str(e)[:300])


async def handle_inbound(phone, kind, text="", button_id=None, test=False, button_title=None, channel="whatsapp", base="", profile_name=None) -> list:
    phone = norm_phone(phone)
    lock = _locks.setdefault(phone, asyncio.Lock())
    async with lock:
        c = await _load(phone, test, channel, base)
        if profile_name:
            c.session["wa_profile_name"] = profile_name
        if kind != "open":
            await log_msg(phone, "in", {"text": text or button_title or button_id, "key": button_id}, "received", test, kind=kind, channel=channel)
        await route(c, kind, text, button_id)
        c.session["updated_at"] = iso()
        c.session["reminded"] = False
        c.session.pop("_id", None)
        await db.wa_sessions.update_one({"phone": phone}, {"$set": c.session}, upsert=True)
        for m in c.out:
            await send_out(phone, m, test, channel)
        return c.out


async def notify(phone, key, _test=False, **v):
    """Order/payout updates are delivered inside the Beauty Club agent (no WhatsApp after the first touch)."""
    c = await _load(phone, _test, "web")
    c.say(key, **v)
    for m in c.out:
        await send_out(phone, m, _test, "web")


async def poll_payouts():
    """Fallback when webhooks are missing/delayed: ask RazorpayX for the status of open payouts."""
    if not P.rzp_configured():
        return 0
    done = 0
    cutoff = iso(now_utc() - timedelta(minutes=2))
    async for p in db.payouts.find({"provider": "razorpayx", "status": {"$in": ["processing", "unknown"]}, "created_at": {"$lte": cutoff}}):
        try:
            if p.get("provider_payout_id"):
                r = await P.rzp_get_payout(p["provider_payout_id"])
            else:
                r = await P.rzp_find_payout_by_ref(p["idempotency_key"])
                if not r:
                    if p["created_at"] < iso(now_utc() - timedelta(minutes=30)):
                        done += await finalize_payout(p["id"], "failed")
                    continue
                await db.payouts.update_one({"id": p["id"]}, {"$set": {"provider_payout_id": r.get("id"), "status": "processing"}})
        except Exception as e:
            log.warning("payout poll failed %s: %s", p["id"], e)
            continue
        await db.payouts.update_one({"id": p["id"]}, {"$set": {"provider_status": r.get("status")}})
        if r.get("status") == "processed":
            done += await finalize_payout(p["id"], "succeeded", r.get("utr"))
        elif r.get("status") in ("rejected", "failed", "cancelled", "reversed"):
            done += await finalize_payout(p["id"], "failed")
    return done


async def run_reminders():
    await poll_payouts()
    s = await bot_settings()
    now = now_utc()
    idle_cut = iso(now - timedelta(minutes=int(s["inactivity_minutes"])))
    reg_cut = iso(now - timedelta(hours=float(s["reg_reminder_hours"])))
    window = iso(now - timedelta(hours=23))
    sent = 0
    async for ss in db.wa_sessions.find({"state": {"$ne": None}, "reminded": {"$ne": True}, "updated_at": {"$gte": window}, "opted_out": {"$ne": True}}):
        is_reg = ss["state"] in REG_STATES
        if (is_reg and ss["updated_at"] > reg_cut) or (not is_reg and ss["updated_at"] > idle_cut):
            continue
        await db.wa_sessions.update_one({"phone": ss["phone"]}, {"$set": {"reminded": True}})
        if (await db.wa_messages.find_one({"phone": ss["phone"], "test": True})) and not await db.wa_messages.find_one({"phone": ss["phone"], "test": False}):
            continue
        await notify(ss["phone"], "reg_reminder" if is_reg else "inactivity")
        sent += 1
    return sent
