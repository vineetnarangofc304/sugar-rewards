# WhatsApp bot go-live changes: brand name setting, scan-before-registration, UPI toggle, test-chat guards, phone formats, settings validation.
# SAFETY: only POST /api/wa/test with 90000xxxxx numbers. Never turns UPI on while running a flow. Restores settings.
import os
import random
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


@pytest.fixture(scope="module")
def admin():
    r = requests.post(f"{API}/auth/login", json={"email": "vineetnarangofc@gmail.com", "password": "Sugar@Rewards2026"}, timeout=30)
    assert r.status_code == 200
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    yield s
    # always restore safe settings
    s.patch(f"{API}/wa/settings", json={"upi_enabled": False, "display_brand_name": "Brown Sugar"})
    assert s.get(f"{API}/wa/settings").json()["upi_enabled"] is False


def newphone():
    return "90000" + str(random.randint(10000, 99999))


def say(s, phone, text=None, button_id=None):
    body = {"phone": phone}
    if text is not None:
        body["text"] = text
    if button_id:
        body["button_id"] = button_id
    r = s.post(f"{API}/wa/test", json=body, timeout=60)
    assert r.status_code == 200, r.text
    return r.json()["replies"]


def keys(rep):
    return [m["key"] for m in rep]


def demo_token():
    return DB.qr_tokens.find_one({"brand_id": "brownsugar", "status": "active", "demo": True})["token"]


def register(s, ph, lang="lang_en"):
    say(s, ph, "hi")
    say(s, ph, button_id=lang)
    say(s, ph, button_id="btn_start_reg")
    say(s, ph, "Test Golive")
    say(s, ph, "TEST_Golive Salon")
    say(s, ph, "400001")
    return say(s, ph, button_id="btn_agree")


# ---- Scan before registration ----
class TestScanBeforeReg:
    def test_claim_new_number_full(self, admin):
        ph = newphone()
        tok = demo_token()
        r = say(admin, ph, f"CLAIM {tok}")
        assert keys(r) == ["lang_select"] and len(r[0]["list"]["rows"]) == 5
        r = say(admin, ph, button_id="lang_en")
        assert keys(r) == ["welcome_new", "scan_before_reg"], keys(r)
        assert r[0]["buttons"] == []
        assert "Welcome to Beauty Club by Brown Sugar!" in r[0]["text"]
        assert "Brownsugar Brown Sugar" not in r[0]["text"]
        assert [b["id"] for b in r[1]["buttons"]] == ["btn_start_reg"]
        assert r[1]["buttons"][0]["title"] == "Start Registration"
        assert "complete your registration first" in r[1]["text"]
        assert keys(say(admin, ph, button_id="btn_start_reg")) == ["ask_name"]
        assert keys(say(admin, ph, "Test Pending")) == ["ask_salon"]
        assert keys(say(admin, ph, "TEST_Pending Salon")) == ["ask_pincode"]
        assert keys(say(admin, ph, "400001")) == ["tnc"]
        r = say(admin, ph, button_id="btn_agree")
        assert keys(r) == ["reg_success", "scan_ok"], keys(r)
        t = DB.qr_tokens.find_one({"token": tok})
        assert t["status"] == "claimed"
        bal = say(admin, ph, button_id="btn_balance")
        assert bal[0]["key"] == "balance"


# ---- Brand wording ----
class TestBrand:
    def test_invalid_qr_wording(self, admin):
        ph = newphone()
        register(admin, ph)
        r = say(admin, ph, "CLAIM QR-doesnotexist999")
        assert r[0]["key"] == "qr_invalid"
        assert "genuine Brown Sugar pack" in r[0]["text"] and "Brownsugar Brown Sugar" not in r[0]["text"]

    def test_display_brand_change(self, admin):
        try:
            r = admin.patch(f"{API}/wa/settings", json={"display_brand_name": "TEST_Brand"})
            assert r.status_code == 200 and r.json()["display_brand_name"] == "TEST_Brand"
            ph = newphone()
            say(admin, ph, "hi")
            r = say(admin, ph, button_id="lang_en")
            assert "Welcome to Beauty Club by TEST_Brand!" in r[0]["text"]
        finally:
            admin.patch(f"{API}/wa/settings", json={"display_brand_name": "Brown Sugar"})
        assert admin.get(f"{API}/wa/settings").json()["display_brand_name"] == "Brown Sugar"


# ---- UPI toggle ----
class TestUpiToggle:
    def test_default_off_and_unavailable(self, admin):
        s = admin.get(f"{API}/wa/settings").json()
        assert s["upi_enabled"] is False
        st = admin.get(f"{API}/wa/status").json()
        assert st["upi_enabled"] is False and st["razorpayx_mode"] == "live"
        ph = newphone()
        register(admin, ph)
        say(admin, ph, f"CLAIM {demo_token()}")
        assert say(admin, ph, button_id="btn_redeem")[0]["key"] == "redeem_choose"
        r = say(admin, ph, button_id="btn_upi")
        assert r[0]["key"] == "redeem_unavailable" and "temporarily unavailable" in r[0]["text"]
        assert DB.payouts.count_documents({"phone": "+91" + ph}) == 0

    def test_toggle_on_off_saves(self, admin):
        try:
            r = admin.patch(f"{API}/wa/settings", json={"upi_enabled": True})
            assert r.status_code == 200 and r.json()["upi_enabled"] is True
        finally:
            r = admin.patch(f"{API}/wa/settings", json={"upi_enabled": False})
        assert r.json()["upi_enabled"] is False
        assert admin.get(f"{API}/wa/status").json()["upi_enabled"] is False


# ---- Test chat guards ----
class TestGuards:
    @pytest.mark.parametrize("p", ["9614448267", "919614448267", "+919614448267"])
    def test_real_member_refused(self, admin, p):
        r = admin.post(f"{API}/wa/test", json={"phone": p, "text": "hi"})
        assert r.status_code == 400 and "belongs to a real member" in r.json()["detail"]

    def test_non_demo_token_not_used(self, admin):
        t = DB.qr_tokens.find_one({"status": "active", "demo": {"$ne": True}})
        if not t:
            pytest.skip("no non-demo active token")
        ph = newphone()
        register(admin, ph)
        r = say(admin, ph, f"CLAIM {t['token']}")
        assert r[0]["key"] == "system_note" and "Test chat only accepts DEMO QR codes" in r[0]["text"]
        assert DB.qr_tokens.find_one({"token": t["token"]})["status"] == "active"

    def test_non_demo_pending_token_after_reg(self, admin):
        t = DB.qr_tokens.find_one({"status": "active", "demo": {"$ne": True}})
        if not t:
            pytest.skip("no non-demo active token")
        ph = newphone()
        say(admin, ph, f"CLAIM {t['token']}")
        say(admin, ph, button_id="lang_en")
        say(admin, ph, button_id="btn_start_reg")
        say(admin, ph, "Test Pend")
        say(admin, ph, "TEST_Pend Salon")
        say(admin, ph, "400001")
        r = say(admin, ph, button_id="btn_agree")
        assert keys(r) == ["reg_success", "system_note"], keys(r)
        assert DB.qr_tokens.find_one({"token": t["token"]})["status"] == "active"


# ---- Phone formats (bot finds member stored as 10 digits / 91XXXXXXXXXX) ----
class TestPhoneFormats:
    @pytest.mark.parametrize("fmt", ["ten", "twelve"])
    def test_lookup_formats(self, admin, fmt):
        ph = newphone()
        stored = ph if fmt == "ten" else "91" + ph
        cid = "TEST_golive_" + ph
        DB.customers.insert_one({"id": cid, "phone": stored, "name": "Test Fmt", "demo": True, "registration_status": "complete",
                                 "brands": ["brownsugar"], "language": "en", "created_at": "2026-11-23T00:00:00+00:00"})
        try:
            r = say(admin, ph, "hi")
            assert keys(r) == ["welcome_back", "main_menu"], keys(r)
            assert "Test Fmt" in r[0]["text"]
            assert DB.customers.count_documents({"phone": {"$in": [ph, "91" + ph, "+91" + ph]}}) == 1
        finally:
            DB.customers.delete_one({"id": cid})


# ---- Settings validation ----
class TestSettingsValidation:
    @pytest.mark.parametrize("body", [{"upi_enabled": "yes"}, {"enabled": 1}, {"maintenance_mode": "true"},
                                      {"reg_reminder_hours": 0}, {"reg_reminder_hours": -1}, {"reg_reminder_hours": True},
                                      {"reg_reminder_hours": "2"}])
    def test_bad(self, admin, body):
        assert admin.patch(f"{API}/wa/settings", json=body).status_code == 400

    def test_valid_saves(self, admin):
        orig = admin.get(f"{API}/wa/settings").json()["reg_reminder_hours"]
        r = admin.patch(f"{API}/wa/settings", json={"reg_reminder_hours": 1.5})
        assert r.status_code == 200 and r.json()["reg_reminder_hours"] == 1.5
        admin.patch(f"{API}/wa/settings", json={"reg_reminder_hours": orig})
        assert admin.get(f"{API}/wa/settings").json()["reg_reminder_hours"] == orig
