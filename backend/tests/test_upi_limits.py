# UPI monthly limit + room-capped max points (no payout created). Temporarily lowers upi_limit_rupees, always restores it.
import os
import requests
import pytest
from tests.test_upi_redemption import API, PHONE, CID, say, k, bal


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{API}/auth/login", json={"email": "vineetnarangofc@gmail.com", "password": "Sugar@Rewards2026"}, timeout=30)
    ss = requests.Session()
    ss.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    return ss


def test_monthly_limit_and_room_cap(s):
    orig = s.get(f"{API}/wa/settings").json()["upi_limit_rupees"]
    if bal(s) < 100:
        r = s.post(f"{API}/customers/{CID}/adjust", json={"brand_id": "brownsugar", "points": 100, "reason": "QA test credit"})
        assert r.status_code == 200, r.text
    assert bal(s) >= 100
    try:
        # this month: one processing (Rs25, kept) + one succeeded (Rs25) => used Rs50
        assert s.patch(f"{API}/wa/settings", json={"upi_limit_rupees": 50}).status_code == 200
        r = say(s, bid="btn_upi")
        assert k(r) == ["upi_limit"], r
        print(r[0]["text"])
        assert "₹50" in r[0]["text"]
        assert s.patch(f"{API}/wa/settings", json={"upi_limit_rupees": 75}).status_code == 200
        r = say(s, bid="btn_upi")
        assert k(r) == ["upi_ask_points"], r
        print(r[0]["text"])
        assert "between 100 and 100 points" in r[0]["text"]
        say(s, bid="btn_cancel")
    finally:
        s.patch(f"{API}/wa/settings", json={"upi_limit_rupees": orig})
    assert s.get(f"{API}/wa/settings").json()["upi_limit_rupees"] == orig
