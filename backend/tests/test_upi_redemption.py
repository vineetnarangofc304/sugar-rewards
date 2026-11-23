# UPI redemption via RazorpayX TEST mode through Test Chat (POST /api/wa/test). Creates exactly ONE payout (reconciled to failed).
# SAFETY: never touches payout 39582e46-3dfe-4ad7-b422-ef168a9b3b9b; never calls Karix webhook; uses only test number 9000011122.
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    with open("/app/frontend/.env") as f:
        for line in f:
            if line.startswith("REACT_APP_BACKEND_URL="):
                BASE_URL = line.split("=", 1)[1].strip().rstrip("/")
API = f"{BASE_URL}/api"
PHONE = "9000011122"
CID = "0b30be31-f585-4015-abdf-59626f7a62b3"
KEEP_PAYOUT = "39582e46-3dfe-4ad7-b422-ef168a9b3b9b"
STATE = {}


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{API}/auth/login", json={"email": "vineetnarangofc@gmail.com", "password": "Sugar@Rewards2026"}, timeout=30)
    assert r.status_code == 200
    ss = requests.Session()
    ss.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    return ss


def say(s, text=None, bid=None):
    body = {"phone": PHONE}
    if text is not None:
        body["text"] = text
    if bid:
        body["button_id"] = bid
    r = s.post(f"{API}/wa/test", json=body, timeout=90)
    assert r.status_code == 200, r.text
    return r.json()["replies"]


def k(rep):
    return [m["key"] for m in rep]


def bal(s):
    return s.get(f"{API}/customers/{CID}").json()["balances"].get("brownsugar", 0)


def start(s):
    assert "main_menu" in k(say(s, bid="btn_menu"))
    r = say(s, bid="btn_redeem")
    assert k(r) == ["redeem_choose"]
    return say(s, bid="btn_upi")


class TestUpiFlow:
    def test_status_and_webhook(self, s):
        st = s.get(f"{API}/wa/status").json()
        assert st["razorpayx"] is True and st["razorpayx_webhook_secret"] is False
        assert requests.post(f"{API}/payouts/razorpayx/webhook", data=b"{}").status_code == 401
        assert requests.post(f"{API}/payouts/razorpayx/webhook", data=b'{"event":"payout.processed"}',
                             headers={"X-Razorpay-Signature": "deadbeef"}).status_code == 401

    def test_points_validation(self, s):
        b = bal(s)
        STATE["bal0"] = b
        assert b >= 100, f"need >=100 pts, have {b}"
        r = start(s)
        assert k(r) == ["upi_ask_points"], r
        assert "between 100 and" in r[0]["text"] and "₹0.25" in r[0]["text"]
        for bad in ("50", "abc", str(b + 1), "-100", "100.5"):
            r = say(s, bad)
            assert k(r) == ["upi_invalid_points"], (bad, r)
            assert "Please enter a valid number" in r[0]["text"]
        r = say(s, "100")
        assert k(r) == ["upi_ask_id"] and "₹25" in r[0]["text"]

    def test_upi_format_validate_change_cancel(self, s):
        r = say(s, "abc")
        assert k(r) == ["upi_bad_format"]
        r = say(s, "success@razorpay")
        assert k(r) == ["upi_validating", "upi_confirm"], r
        t = r[1]["text"]
        assert "Razorpay Customer" in t and "Points: 100" in t and "₹25" in t
        assert [b["id"] for b in r[1]["buttons"]] == ["btn_confirm", "btn_change_upi", "btn_cancel"]
        r = say(s, bid="btn_change_upi")
        assert k(r) == ["upi_ask_id"]
        r = say(s, "success@razorpay")
        assert k(r)[-1] == "upi_confirm"
        r = say(s, bid="btn_cancel")
        assert k(r) == ["redeem_cancelled"]
        assert "No points were deducted" in r[0]["text"]
        assert bal(s) == STATE["bal0"]

    def test_confirm_creates_payout(self, s):
        start(s)
        say(s, "100")
        r = say(s, "success@razorpay")
        assert k(r)[-1] == "upi_confirm"
        r = say(s, bid="btn_confirm")
        assert k(r) == ["upi_processing"] and "₹25 is being processed" in r[0]["text"], r
        assert bal(s) == STATE["bal0"] - 100
        rows = [p for p in s.get(f"{API}/payouts").json()["payouts"] if p.get("phone") == "+91" + PHONE and p["id"] != KEEP_PAYOUT]
        p = max(rows, key=lambda x: x["created_at"])
        print("NEW PAYOUT", p["id"], p.get("provider_payout_id"), p["status"])
        assert p["status"] == "processing" and p["provider"] == "razorpayx"
        assert (p.get("provider_payout_id") or "").startswith("pout_")
        STATE["pid"] = p["id"]
        led = s.get(f"{API}/customers/{CID}").json()["ledger"]
        assert any(e["type"] == "redeem_reserve" and e["points"] == -100 and e["ref_id"] == p["redemption_id"] for e in led)

    def test_reconcile_failed_returns_points(self, s):
        pid = STATE["pid"]
        assert s.post(f"{API}/payouts/{pid}/reconcile?outcome=bogus").status_code == 400
        r = s.post(f"{API}/payouts/{pid}/reconcile?outcome=failed")
        assert r.status_code == 200 and r.json()["status"] == "failed"
        assert bal(s) == STATE["bal0"]
        assert s.post(f"{API}/payouts/{pid}/reconcile?outcome=failed").status_code == 409
        assert s.post(f"{API}/payouts/{pid}/reconcile?outcome=succeeded").status_code == 409
        msgs = s.get(f"{API}/wa/conversations/%2B91{PHONE}").json()
        fail = [m for m in msgs if m.get("key") == "upi_failed"]
        assert fail, "no upi_failed message logged"
        last = max(fail, key=lambda m: m["at"])
        assert last["status"] == "test" and "could not be completed" in last["text"] and "returned" in last["text"]
        led = s.get(f"{API}/customers/{CID}").json()["ledger"]
        assert any(e["type"] == "redeem_release" and e["points"] == 100 for e in led)
        assert bal(s) == STATE["bal0"]

    def test_reconcile_404_and_keep_payout_untouched(self, s):
        assert s.post(f"{API}/payouts/nope-xyz/reconcile?outcome=failed").status_code == 404
        p = [x for x in s.get(f"{API}/payouts").json()["payouts"] if x["id"] == KEEP_PAYOUT][0]
        assert p["status"] == "processing"

    def test_reconcile_requires_finance_role(self, s):
        r = requests.post(f"{API}/auth/login", json={"email": "arjun.ops@tagnpay.app", "password": "Demo@2026"}, timeout=30)
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        assert requests.post(f"{API}/payouts/{STATE['pid']}/reconcile?outcome=failed", headers=h).status_code == 403
