# Beauty Club agent hand-off: WhatsApp first touch (register + points + coupon + cta link), /club/<token> web agent,
# profile capture, flow parity (balance/UPI off/catalogue/order), dispatch notify in agent, AI answers, security, coupons, settings validation.
# SAFETY: only POST /api/wa/test with 90000xxxxx numbers + /api/club links it returns. UPI never enabled. Settings restored.
import os
import random
import re
import pytest
import requests
from pymongo import MongoClient
from dotenv import load_dotenv

BASE_URL = ""
with open("/app/frontend/.env") as f:
    for line in f:
        if line.startswith("REACT_APP_BACKEND_URL="):
            BASE_URL = line.split("=", 1)[1].strip().rstrip("/")
API = f"{BASE_URL}/api"
load_dotenv("/app/backend/.env")
DB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
STATE = {}


@pytest.fixture(scope="module")
def admin():
    r = requests.post(f"{API}/auth/login", json={"email": "vineetnarangofc@gmail.com", "password": "Sugar@Rewards2026"}, timeout=30)
    assert r.status_code == 200
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    s.headers["Origin"] = BASE_URL
    yield s
    s.patch(f"{API}/wa/settings", json={"upi_enabled": False})
    assert s.get(f"{API}/wa/settings").json()["upi_enabled"] is False


def newphone():
    return "90000" + str(random.randint(10000, 99999))


def demo_token():
    t = DB.qr_tokens.find_one({"brand_id": "brownsugar", "status": "active", "demo": True})
    assert t, "no demo tokens left"
    return t["token"]


def wa(s, phone, text, name="TEST_QA Member"):
    r = s.post(f"{API}/wa/test", json={"phone": phone, "text": text, "profile_name": name}, timeout=60)
    assert r.status_code == 200, r.text
    return r.json()["replies"]


def club_tok(rep):
    m = [x for x in rep if x["key"] == "continue_link"][0]
    return m["cta"]["url"].rsplit("/club/", 1)[1]


def cm(tok, text=None, bid=None, timeout=60):
    body = {"text": text} if text else {"button_id": bid, "button_title": bid}
    r = requests.post(f"{API}/club/{tok}/message", json=body, timeout=timeout)
    assert r.status_code == 200, r.text
    return r.json()["replies"]


def keys(rep):
    return [m["key"] for m in rep]


class TestFirstTouch:
    def test_claim_first_touch(self, admin):
        ph = newphone()
        tok = demo_token()
        rep = wa(admin, ph, f"CLAIM {tok}", name="TEST_QA Ritu")
        assert keys(rep) == ["wa_registered", "scan_ok", "coupon", "continue_link"], keys(rep)
        assert "TEST_QA Ritu" in rep[0]["text"] and ph in rep[0]["text"]
        assert all(m["buttons"] == [] and not m.get("list") for m in rep)
        assert re.search(r"BS-[0-9A-F]{6}", rep[2]["text"]), rep[2]["text"]
        cta = rep[3]["cta"]
        assert cta["label"] == "Open Beauty Club" and cta["url"].startswith(f"{BASE_URL}/club/")
        STATE.update(phone=ph, tok1=club_tok(rep), code=re.search(r"BS-[0-9A-F]{6}", rep[2]["text"]).group(0))
        c = DB.coupons.find_one({"code": STATE["code"]})
        assert c and c["demo"] is True and c["expires_at"][:4] in ("2026", "2027")

    def test_hi_second_message_new_link(self, admin):
        rep = wa(admin, STATE["phone"], "hi")
        assert keys(rep) == ["continue_link"]
        STATE["tok2"] = club_tok(rep)
        assert STATE["tok2"] != STATE["tok1"]
        assert requests.get(f"{API}/club/{STATE['tok1']}", timeout=30).status_code == 200

    def test_nondemo_token_refused(self, admin):
        nd = DB.qr_tokens.find_one({"brand_id": "brownsugar", "status": "active", "demo": {"$ne": True}})
        rep = wa(admin, newphone(), f"CLAIM {nd['token']}")
        assert "system_note" in keys(rep) and "coupon" not in keys(rep)
        assert DB.qr_tokens.find_one({"token": nd["token"]})["status"] == "active"

    def test_real_member_refused(self, admin):
        r = admin.post(f"{API}/wa/test", json={"phone": "9614448267", "text": "hi"}, timeout=30)
        assert r.status_code == 400


class TestAgent:
    def test_open_lang_profile(self):
        tok = STATE["tok2"]
        d = requests.get(f"{API}/club/{tok}", timeout=30).json()
        assert d["messages"][-1]["key"] == "lang_select"
        rep = cm(tok, bid="lang_en")
        assert keys(rep) == ["language_changed", "profile_intro", "ask_salon"], keys(rep)
        assert [b["id"] for b in rep[2]["buttons"]] == ["btn_skip"]
        assert keys(cm(tok, "TEST_QA Glow Salon")) == ["ask_pincode"]
        assert keys(cm(tok, "012345")) == ["invalid_pincode"]
        assert keys(cm(tok, "400001")) == ["tnc"]
        rep = cm(tok, bid="btn_agree")
        assert keys(rep) == ["profile_done", "main_menu"]
        assert [r["id"] for r in rep[1]["list"]["rows"]] == ["btn_balance", "btn_redeem", "btn_change_lang", "btn_help"]
        cust = DB.customers.find_one({"phone": "+91" + STATE["phone"]})
        assert cust["salon_name"] == "TEST_QA Glow Salon" and cust["pincode"] == "400001" and cust["profile_status"] == "complete"
        # reload: history persists, not re-asked
        d2 = requests.get(f"{API}/club/{tok}", timeout=30).json()
        assert len(d2["messages"]) >= len(d["messages"]) + 10
        assert d2["messages"][-1]["key"] == "main_menu"

    def test_balance_upi_off(self):
        tok = STATE["tok2"]
        rep = cm(tok, bid="btn_balance")
        assert keys(rep) == ["balance"]
        STATE["bal"] = int(re.search(r"(\d+)", rep[0]["text"].split("balance", 1)[-1] if "balance" in rep[0]["text"] else rep[0]["text"]).group(1))
        assert keys(cm(tok, bid="btn_redeem")) == ["redeem_choose"]
        rep = cm(tok, bid="btn_upi")
        assert keys(rep) == ["redeem_unavailable"]
        assert "temporarily unavailable" in rep[0]["text"].lower()

    def test_product_order_and_dispatch_notify(self, admin):
        r = admin.post(f"{API}/rewards", json={"brand_id": "brownsugar", "name": "TEST_QA_Club Kit", "points_required": 5, "stock": 1,
                                                "description": "QA test reward"}, timeout=30)
        assert r.status_code == 200, r.text
        rid = r.json()["id"]
        STATE["rid"] = rid
        tok = STATE["tok2"]
        rep = cm(tok, bid="btn_product")
        assert keys(rep) == ["cat_list"]
        assert f"prod_{rid}" in [x["id"] for x in rep[0]["list"]["rows"]]
        assert keys(cm(tok, bid=f"prod_{rid}")) == ["product_detail"]
        assert keys(cm(tok, bid="btn_order_this")) == ["addr_house"]
        for t, k in (("12B", "addr_area"), ("Test Area", "addr_city"), ("Mumbai", "addr_state"), ("Maharashtra", "addr_pincode"),
                     ("400001", "addr_landmark"), ("SKIP", "order_confirm")):
            assert keys(cm(tok, t)) == [k]
        rep = cm(tok, bid="btn_confirm_order")
        assert keys(rep) == ["order_placed"]
        o = DB.reward_orders.find_one({"reward_id": rid})
        assert o and o["status"] == "placed"
        r = admin.post(f"{API}/orders/{o['id']}/status", json={"status": "dispatched", "courier": "TEST_QA Courier", "tracking_id": "TQA123"}, timeout=30)
        assert r.status_code == 200, r.text
        import time
        time.sleep(3)
        msgs = requests.get(f"{API}/club/{tok}", timeout=30).json()["messages"]
        assert any(m["key"] == "order_dispatched" for m in msgs), "dispatched update not delivered to agent history"

    def test_agent_claim_and_hindi(self):
        tok = STATE["tok2"]
        rep = cm(tok, f"CLAIM {demo_token()}")
        assert keys(rep) == ["scan_ok"], keys(rep)
        rep = cm(tok, bid="btn_change_lang")
        assert keys(rep) == ["change_language"]
        rep = cm(tok, bid="lang_hi")
        assert keys(rep) == ["language_changed", "main_menu"], keys(rep)
        assert re.search(r"[\u0900-\u097F]", rep[0]["text"] + rep[1]["text"])
        rep = cm(tok, bid="lang_en")
        assert keys(rep) == ["language_changed", "main_menu"]


class TestAI:
    def test_ai_on_topic(self):
        tok = STATE["tok2"]
        rep = cm(tok, "how many points do I need to redeem?", timeout=90)
        assert keys(rep) == ["ai_answer"], keys(rep)
        assert "100" in rep[0]["text"]
        assert rep[0]["buttons"][0]["id"] == "btn_menu"
        STATE["ai1"] = rep[0]["text"]

    def test_ai_balance(self):
        tok = STATE["tok2"]
        rep = cm(tok, "what is my balance?", timeout=90)
        assert keys(rep) == ["ai_answer"]
        STATE["ai2"] = rep[0]["text"]

    def test_ai_off_topic(self):
        rep = cm(STATE["tok2"], "who won the cricket match?", timeout=90)
        assert keys(rep) == ["ai_answer"]
        STATE["ai3"] = rep[0]["text"]
        print("AI:", STATE)


class TestSkipAndSecurity:
    def test_skip_path(self, admin):
        ph = newphone()
        rep = wa(admin, ph, "hi", name="TEST_QA Skip")
        assert keys(rep) == ["wa_registered", "continue_link"]
        tok = club_tok(rep)
        requests.get(f"{API}/club/{tok}", timeout=30)
        cm(tok, bid="lang_en")
        rep = cm(tok, bid="btn_skip")
        assert keys(rep) == ["main_menu"]
        # new link -> not re-asked
        tok2 = club_tok(wa(admin, ph, "hi"))
        assert requests.get(f"{API}/club/{tok2}", timeout=30).json()["messages"][-1]["key"] == "main_menu"
        assert keys(cm(tok2, bid="btn_menu")) == ["main_menu"]

    def test_invalid_and_empty(self):
        assert requests.get(f"{API}/club/invalidtoken", timeout=30).status_code == 401
        assert requests.post(f"{API}/club/invalidtoken/message", json={"text": "hi"}, timeout=30).status_code == 401
        assert requests.post(f"{API}/club/{STATE['tok2']}/message", json={}, timeout=30).status_code == 400
        assert requests.post(f"{API}/club/{STATE['tok2']}/message", json={"text": "   "}, timeout=30).status_code == 400

    def test_coupons_list(self, admin):
        r = admin.get(f"{API}/coupons", timeout=30)
        assert r.status_code == 200
        assert any(c["code"] == STATE["code"] and "_id" not in c for c in r.json())
        assert requests.get(f"{API}/coupons", timeout=30).status_code in (401, 403)

    def test_settings_validation(self, admin):
        before = admin.get(f"{API}/wa/settings").json()
        assert admin.patch(f"{API}/wa/settings", json={"public_app_url": "http://x.com"}).status_code == 400
        assert admin.patch(f"{API}/wa/settings", json={"coupon_valid_days": 0}).status_code == 400
        assert admin.patch(f"{API}/wa/settings", json={"coupon_enabled": "yes"}).status_code == 400
        assert admin.patch(f"{API}/wa/settings", json={"coupon_offer_text": "x"}).status_code == 400
        after = admin.get(f"{API}/wa/settings").json()
        for k in ("public_app_url", "coupon_valid_days", "coupon_enabled", "coupon_offer_text", "upi_enabled"):
            assert before[k] == after[k]
