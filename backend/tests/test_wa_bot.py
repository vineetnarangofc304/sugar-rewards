# WhatsApp Beauty Club bot (doc points 6 & 7): test chat journeys, templates, rewards/orders, security, QR export regression.
# SAFETY: only uses POST /api/wa/test (no real sends). Never calls real karix webhook token or real cron secret.
import os
import random
import io
import zipfile
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    with open("/app/frontend/.env") as f:
        for line in f:
            if line.startswith("REACT_APP_BACKEND_URL="):
                BASE_URL = line.split("=", 1)[1].strip().rstrip("/")
API = f"{BASE_URL}/api"


def login(email, pw):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    assert r.status_code == 200, r.text
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    return s


@pytest.fixture(scope="module")
def admin():
    return login("vineetnarangofc@gmail.com", "Sugar@Rewards2026")


def newphone():
    return "90000" + str(random.randint(10000, 99999))


def say(s, phone, text=None, button_id=None, kind=None):
    body = {"phone": phone}
    if text is not None:
        body["text"] = text
    if button_id:
        body["button_id"] = button_id
    if kind:
        body["kind"] = kind
    r = s.post(f"{API}/wa/test", json=body, timeout=60)
    assert r.status_code == 200, r.text
    return r.json()["replies"]


def keys(rep):
    return [m["key"] for m in rep]


def active_tokens(n=3):
    from pymongo import MongoClient
    from dotenv import load_dotenv
    load_dotenv("/app/backend/.env")
    db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    return [t["token"] for t in db.qr_tokens.find({"brand_id": "brownsugar", "status": "active", "demo": True}).limit(n)]


def register(s, phone, lang="lang_hi"):
    assert keys(say(s, phone, "hi"))[0] == "lang_select"
    r = say(s, phone, button_id=lang)
    assert r[0]["key"] == "welcome_new" and r[0]["buttons"][0]["id"] == "btn_start_reg"
    assert keys(say(s, phone, button_id="btn_start_reg")) == ["ask_name"]
    assert keys(say(s, phone, "Test Qa User")) == ["ask_salon"]
    assert keys(say(s, phone, "TEST_QA Salon")) == ["ask_pincode"]
    assert keys(say(s, phone, "012345")) == ["invalid_pincode"]
    r = say(s, phone, "400001")
    assert r[0]["key"] == "tnc" and [b["id"] for b in r[0]["buttons"]] == ["btn_agree", "btn_view_tnc"]
    return say(s, phone, button_id="btn_agree")


# ---- Test chat endpoint auth/validation ----
class TestWaTestEndpoint:
    def test_requires_admin(self):
        for e in ("sam.support@tagnpay.app", "neha.brand@tagnpay.app"):
            s = login(e, "Demo@2026")
            assert s.post(f"{API}/wa/test", json={"phone": newphone(), "text": "hi"}).status_code == 403

    def test_invalid_phone(self, admin):
        assert admin.post(f"{API}/wa/test", json={"phone": "123", "text": "hi"}).status_code == 400

    def test_shape_and_lang_list(self, admin):
        r = say(admin, newphone(), "hi")
        m = r[0]
        assert set(["key", "text", "buttons", "list"]).issubset(m.keys()) or "list" in m
        assert len(m["list"]["rows"]) == 5


# ---- Full journey ----
class TestJourney:
    def test_full_journey(self, admin):
        ph = newphone()
        r = register(admin, ph)
        assert keys(r) == ["reg_success", "main_menu"]
        tok = active_tokens(1)[0]
        r = say(admin, ph, f"CLAIM {tok}")
        assert r[0]["key"] == "scan_ok", r
        r = say(admin, ph, f"CLAIM {tok}")
        assert r[0]["key"] == "qr_used_self"
        assert "{date}" not in r[0]["text"]
        assert say(admin, ph, "CLAIM QR-doesnotexist123")[0]["key"] == "qr_invalid"
        assert say(admin, ph, button_id="btn_balance")[0]["key"] == "balance"
        assert say(admin, ph, button_id="btn_redeem")[0]["key"] == "redeem_choose"
        # UPI redemption toggle (upi_enabled) defaults OFF -> unavailable; cancel without paying
        assert say(admin, ph, button_id="btn_upi")[0]["key"] in ("redeem_unavailable", "redeem_min", "upi_ask_points")
        say(admin, ph, button_id="btn_cancel")
        assert say(admin, ph, button_id="btn_change_lang")[0]["key"] == "change_language"
        r = say(admin, ph, button_id="lang_ta")
        assert r[0]["key"] == "language_changed" and "தமிழ்" in r[0]["text"] and "மொழி" in r[0]["text"]
        assert say(admin, ph, kind="image")[0]["key"] == "non_text"
        assert keys(say(admin, ph, "asdkjhqwe")) == ["unrecognised", "main_menu"]
        assert say(admin, ph, "STOP")[0]["key"] == "opted_out"
        assert say(admin, ph, "hi") == []
        assert keys(say(admin, ph, "START"))[0] == "welcome_back"

    def test_scan_before_registration(self, admin):
        ph = newphone()
        tok = active_tokens(1)[0]
        r = say(admin, ph, f"CLAIM {tok}")
        assert r[0]["key"] == "lang_select"
        r = say(admin, ph, button_id="lang_en")
        print("after lang pick:", keys(r))
        # pending scan must survive and be credited after registration
        say(admin, ph, button_id="btn_start_reg")
        say(admin, ph, "Pending Scan")
        say(admin, ph, "TEST_QA Parlour")
        say(admin, ph, "560001")
        r = say(admin, ph, button_id="btn_agree")
        assert "reg_success" in keys(r) and "scan_ok" in keys(r), keys(r)

    def test_scan_before_reg_with_lang(self, admin):
        ph = newphone()
        say(admin, ph, "hi")
        say(admin, ph, button_id="lang_en")
        r = say(admin, ph, "CLAIM QR-doesnotexist123")
        assert r[0]["key"] == "scan_before_reg" and r[0]["buttons"][0]["id"] == "btn_resume"


# ---- Templates ----
class TestTemplates:
    def test_template_edit_reset(self, admin):
        r = admin.put(f"{API}/wa/templates/help/en", json={"text": "TEST_QA help text"})
        assert r.status_code == 200
        ph = newphone()
        register(admin, ph, "lang_en")
        assert say(admin, ph, button_id="btn_help")[0]["text"] == "TEST_QA help text"
        assert admin.put(f"{API}/wa/templates/help/en", json={"text": ""}).json().get("reset")
        assert "Need help" in say(admin, ph, button_id="btn_help")[0]["text"]

    def test_template_validation(self, admin):
        assert admin.put(f"{API}/wa/templates/help/en", json={"text": "x" * 1025}).status_code == 400
        assert admin.put(f"{API}/wa/templates/nokey/en", json={"text": "x"}).status_code == 404


# ---- Settings ----
class TestSettings:
    def test_settings_validation_and_persist(self, admin):
        orig = admin.get(f"{API}/wa/settings").json()
        assert "webhook_token" not in orig
        assert admin.patch(f"{API}/wa/settings", json={"scan_limit_per_day": 0}).status_code == 400
        r = admin.patch(f"{API}/wa/settings", json={"delivery_days": orig["delivery_days"] + 1})
        assert r.status_code == 200 and r.json()["delivery_days"] == orig["delivery_days"] + 1
        admin.patch(f"{API}/wa/settings", json={"delivery_days": orig["delivery_days"]})
        st = admin.get(f"{API}/wa/status").json()
        assert st["live"] is True and st["karix_api_key"] is True and st["razorpayx"] is True


# ---- Rewards + orders ----
class TestRewardsOrders:
    def test_reward_validation(self, admin):
        b = {"brand_id": "brownsugar", "name": "X" * 25, "points_required": 5, "stock": 1}
        assert admin.post(f"{API}/rewards", json=b).status_code == 400
        assert admin.post(f"{API}/rewards", json={**b, "name": "TEST_QA_v", "points_required": "5"}).status_code == 400
        assert admin.post(f"{API}/rewards", json={**b, "name": "TEST_QA_v", "stock": 1.5}).status_code == 400

    def test_order_flow(self, admin):
        rw = admin.post(f"{API}/rewards", json={"brand_id": "brownsugar", "name": f"TEST_QA_{random.randint(100,999)}",
                                                "description": "qa", "points_required": 1, "stock": 1}).json()
        big = admin.post(f"{API}/rewards", json={"brand_id": "brownsugar", "name": "TEST_QA_big",
                                                 "points_required": 9_000_000, "stock": 5}).json()
        try:
            ph = newphone()
            register(admin, ph, "lang_en")
            tok = active_tokens(1)[0]
            bal0 = None
            assert say(admin, ph, f"CLAIM {tok}")[0]["key"] == "scan_ok"
            say(admin, ph, button_id="btn_redeem")
            r = say(admin, ph, button_id="btn_product")
            assert r[0]["key"] == "cat_list"
            assert any(x["id"] == f"prod_{rw['id']}" for x in r[0]["list"]["rows"])
            assert say(admin, ph, button_id=f"prod_{rw['id']}")[0]["key"] == "product_detail"
            assert say(admin, ph, button_id="btn_order_this")[0]["key"] == "addr_house"
            assert say(admin, ph, "12 Test Lane")[0]["key"] == "addr_area"
            assert say(admin, ph, "Andheri")[0]["key"] == "addr_city"
            assert say(admin, ph, "Mumbai")[0]["key"] == "addr_state"
            assert say(admin, ph, "Maharashtra")[0]["key"] == "addr_pincode"
            assert say(admin, ph, "000111")[0]["key"] == "addr_bad_pincode"
            assert say(admin, ph, "400053")[0]["key"] == "addr_landmark"
            assert say(admin, ph, "SKIP")[0]["key"] == "order_confirm"
            r = say(admin, ph, button_id="btn_confirm_order")
            assert r[0]["key"] == "order_placed" and "BC" in r[0]["text"]
            rws = {x["id"]: x for x in admin.get(f"{API}/rewards").json()}
            assert rws[rw["id"]]["stock"] == 0
            # out of stock
            say(admin, ph, button_id=f"prod_{rw['id']}")
            assert say(admin, ph, button_id="btn_order_this")[0]["key"] == "product_oos"
            # insufficient
            say(admin, ph, button_id=f"prod_{big['id']}")
            r = say(admin, ph, button_id="btn_order_this")
            assert r[0]["key"] == "product_insufficient" and "{shortfall}" not in r[0]["text"]
            # orders transitions
            o = [x for x in admin.get(f"{API}/orders").json() if x["reward_id"] == rw["id"]][0]
            assert o["demo"] is True and o["status"] == "placed"
            assert admin.post(f"{API}/orders/{o['id']}/status", json={"status": "delivered"}).status_code == 409
            assert admin.post(f"{API}/orders/{o['id']}/status", json={"status": "dispatched"}).status_code == 400
            bal_before = say(admin, ph, button_id="btn_balance")[0]["text"]
            r = admin.post(f"{API}/orders/{o['id']}/status", json={"status": "dispatched", "courier": "TEST", "tracking_id": "T1"})
            assert r.status_code == 200 and r.json()["status"] == "dispatched"
            r = admin.post(f"{API}/orders/{o['id']}/status", json={"status": "cancelled", "reason": "qa"})
            assert r.status_code == 200
            rws = {x["id"]: x for x in admin.get(f"{API}/rewards").json()}
            assert rws[rw["id"]]["stock"] == 1
            bal_after = say(admin, ph, button_id="btn_balance")[0]["text"]
            print("balance before/after cancel:", bal_before, "|", bal_after)
            assert bal_before != bal_after
            assert admin.post(f"{API}/orders/{o['id']}/status", json={"status": "delivered"}).status_code == 409
        finally:
            for x in (rw, big):
                admin.patch(f"{API}/rewards/{x['id']}", json={"active": False})


# ---- Conversations ----
class TestConversations:
    def test_list_and_thread(self, admin):
        rows = admin.get(f"{API}/wa/conversations").json()
        t = [r for r in rows if r.get("test")]
        assert t
        th = admin.get(f"{API}/wa/conversations/{t[0]['raw_phone']}").json()
        assert {m["direction"] for m in th} == {"in", "out"}


# ---- Security ----
class TestSecurity:
    def test_webhooks_and_cron(self):
        assert requests.post(f"{API}/wa/karix/webhook/wrongtoken", json={}).status_code == 401
        assert requests.post(f"{API}/payouts/razorpayx/webhook", data=b"{}", headers={"X-Razorpay-Signature": "bad"}).status_code == 401
        assert requests.post(f"{API}/cron/wa-reminders").status_code == 401
        assert requests.post(f"{API}/cron/wa-reminders", headers={"Authorization": "Bearer nope"}).status_code == 401


# ---- QR export regression ----
class TestQrExport:
    def test_csv_and_zip(self, admin):
        bid = "7a48d043-a82d-41cd-b103-b315dcf43538"
        r = admin.get(f"{API}/qr/batches/{bid}/export")
        assert r.status_code == 200
        lines = r.text.strip().splitlines()
        hdr = lines[0].split(",")
        assert hdr[-1].strip() == "token", hdr
        row = lines[1].split(",")
        pi = hdr.index("qr_payload")
        assert row[pi] == f"https://wa.me/918076181988?text=CLAIM%20{row[-1].strip()}", row
        assert int(r.headers.get("X-Row-Count")) == 50 == len(lines) - 1
        z = admin.get(f"{API}/qr/batches/{bid}/export-images", timeout=120)
        assert z.status_code == 200
        assert len(zipfile.ZipFile(io.BytesIO(z.content)).namelist()) >= 50

    def test_reconcile_terminal_409(self, admin):
        ps = admin.get(f"{API}/payouts").json()
        ps = ps if isinstance(ps, list) else ps.get("items", ps.get("payouts", []))
        term = [p for p in ps if p["status"] in ("succeeded", "failed")]
        assert term
        assert admin.post(f"{API}/payouts/{term[0]['id']}/reconcile?outcome=succeeded").status_code == 409
