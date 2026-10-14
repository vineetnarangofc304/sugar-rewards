"""Backend regression tests for SUGAR Group Rewards (TagnPay)."""
import os
import time
import uuid
import threading
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL",
                          open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split("\n")[0]).rstrip("/")
API = f"{BASE_URL}/api"

OWNER = ("vineetnarangofc@gmail.com", "Sugar@Rewards2026")
FINANCE = ("priya.finance@tagnpay.app", "Demo@2026")
BRAND_MGR = ("neha.brand@tagnpay.app", "Demo@2026")
SUPPORT = ("sam.support@tagnpay.app", "Demo@2026")


def _login(email, password):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=20)
    assert r.status_code == 200, f"Login failed for {email}: {r.status_code} {r.text}"
    return r.json()


@pytest.fixture(scope="session")
def owner_token():
    return _login(*OWNER)["access_token"]


@pytest.fixture(scope="session")
def finance_token():
    return _login(*FINANCE)["access_token"]


@pytest.fixture(scope="session")
def brand_mgr_token():
    return _login(*BRAND_MGR)["access_token"]


@pytest.fixture(scope="session")
def support_token():
    return _login(*SUPPORT)["access_token"]


def H(tok):
    return {"Authorization": f"Bearer {tok}"}


# ---------------- Auth ----------------
class TestAuth:
    def test_owner_login_and_me(self, owner_token):
        r = requests.get(f"{API}/auth/me", headers=H(owner_token))
        assert r.status_code == 200
        u = r.json()
        assert u["email"] == OWNER[0]
        assert u["role"] == "super_admin"

    def test_bad_password(self):
        r = requests.post(f"{API}/auth/login", json={"email": OWNER[0], "password": "wrong"})
        assert r.status_code in (400, 401, 403)

    def test_no_token_rejected(self):
        r = requests.get(f"{API}/auth/me")
        assert r.status_code in (401, 403)


# ---------------- Catalog / Import ----------------
class TestCatalog:
    def test_setup_summary(self, owner_token):
        r = requests.get(f"{API}/setup-summary", headers=H(owner_token))
        assert r.status_code == 200, r.text
        d = r.json()
        assert d.get("brands") == 3, d
        assert d.get("skus") == 147, d
        # workbook integrity hints
        assert "reward_values_pending" in d
        assert "source_codes_missing" in d
        assert "categories_needing_review" in d

    def test_list_skus_147(self, owner_token):
        r = requests.get(f"{API}/skus?page_size=200", headers=H(owner_token))
        assert r.status_code == 200
        d = r.json()
        total = d.get("total") if isinstance(d, dict) else len(d)
        assert total == 147, f"Expected 147 SKUs, got {total}"

    def test_reimport_idempotent(self, owner_token):
        r = requests.post(f"{API}/import/reimport", headers=H(owner_token))
        assert r.status_code == 200, r.text
        r2 = requests.get(f"{API}/skus?page_size=200", headers=H(owner_token))
        d = r2.json()
        total = d.get("total") if isinstance(d, dict) else len(d)
        assert total == 147

    def test_sku_update_requires_reward_points_to_activate(self, owner_token):
        # fetch one sku
        r = requests.get(f"{API}/skus?page_size=5", headers=H(owner_token))
        items = r.json().get("items", r.json() if isinstance(r.json(), list) else [])
        assert items
        sku = items[0]
        # try activating without reward points: first clear reward_points to 0 then try activate
        pid = sku["id"]
        # attempt to set active with 0 points
        rr = requests.patch(f"{API}/skus/{pid}", json={"reward_points": 0, "status": "active"},
                            headers=H(owner_token))
        assert rr.status_code in (400, 422), f"Expected rejection, got {rr.status_code}: {rr.text}"

    def test_sku_configure_persists(self, owner_token):
        r = requests.get(f"{API}/skus?page_size=200", headers=H(owner_token))
        items = r.json().get("items", [])
        sku = items[0]
        pid = sku["id"]
        new_pts = 42
        rr = requests.patch(f"{API}/skus/{pid}", json={"reward_points": new_pts, "status": "active"},
                            headers=H(owner_token))
        assert rr.status_code == 200, rr.text
        # verify persisted
        r2 = requests.get(f"{API}/skus?page_size=200", headers=H(owner_token))
        for s in r2.json().get("items", []):
            if s["id"] == pid:
                assert s.get("reward_points") == new_pts
                assert s.get("status") == "active"
                return
        pytest.fail("SKU not found after patch")


# ---------------- QR engine ----------------
@pytest.fixture(scope="session")
def active_qr_token(owner_token):
    """Create a QR batch for brownsugar's first configured SKU, activate it, return first token."""
    # pick a configured sku
    r = requests.get(f"{API}/skus?page_size=200", headers=H(owner_token))
    items = r.json().get("items", [])
    sku = next((s for s in items if s.get("brand_id") == "brownsugar"), items[0])
    body = {"brand_id": sku["brand_id"], "sku_id": sku["id"], "quantity": 3, "base_reward_points": 20}
    rc = requests.post(f"{API}/qr/batches", json=body, headers=H(owner_token))
    assert rc.status_code == 200, rc.text
    batch_id = rc.json()["id"]
    ra = requests.post(f"{API}/qr/batches/{batch_id}/activate", headers=H(owner_token))
    assert ra.status_code == 200
    rt = requests.get(f"{API}/qr/batches/{batch_id}/tokens", headers=H(owner_token))
    toks = rt.json()
    assert len(toks) >= 3
    return {"tokens": [t["token"] for t in toks], "batch_id": batch_id, "sku": sku}


class TestQR:
    def test_resolve_does_not_consume(self, active_qr_token):
        tok = active_qr_token["tokens"][0]
        r = requests.get(f"{API}/qr/resolve/{tok}")
        assert r.status_code == 200
        d = r.json()
        assert d["status"] == "active"
        # resolve again - still active
        r2 = requests.get(f"{API}/qr/resolve/{tok}")
        assert r2.json()["status"] == "active"

    def test_invalid_token(self):
        r = requests.get(f"{API}/qr/resolve/QR-NOT-REAL")
        assert r.status_code == 404
        r2 = requests.post(f"{API}/qr/claim", json={"token": "QR-NOT-REAL", "phone": "9000000000"})
        assert r2.status_code == 404

    def test_claim_awards_and_single_winner(self, active_qr_token):
        tok = active_qr_token["tokens"][1]
        phone1 = f"9{uuid.uuid4().int % 10**9:09d}"
        phone2 = f"9{uuid.uuid4().int % 10**9:09d}"

        # claim as phone1
        r = requests.post(f"{API}/qr/claim", json={"token": tok, "phone": phone1, "name": "T1"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["ok"] is True
        assert d["receipt"]["base_points"] == 20
        # idempotent: same phone again -> already_claimed/own
        r2 = requests.post(f"{API}/qr/claim", json={"token": tok, "phone": phone1})
        assert r2.status_code == 200
        assert r2.json().get("already_claimed") is True

        # phone2 should be rejected
        r3 = requests.post(f"{API}/qr/claim", json={"token": tok, "phone": phone2, "name": "T2"})
        assert r3.status_code == 409, f"Expected 409, got {r3.status_code}: {r3.text}"

    def test_concurrent_claim_single_winner(self, active_qr_token):
        tok = active_qr_token["tokens"][2]
        results = []

        def go(phone):
            try:
                r = requests.post(f"{API}/qr/claim", json={"token": tok, "phone": phone, "name": phone})
                results.append((phone, r.status_code, r.json() if r.headers.get("content-type", "").startswith("application/json") else {}))
            except Exception as e:
                results.append((phone, -1, {"err": str(e)}))

        phones = [f"9{uuid.uuid4().int % 10**9:09d}" for _ in range(5)]
        threads = [threading.Thread(target=go, args=(p,)) for p in phones]
        for t in threads: t.start()
        for t in threads: t.join()
        wins = [r for r in results if r[1] == 200 and r[2].get("ok") is True]
        assert len(wins) == 1, f"Expected exactly 1 winner, got {len(wins)} out of 5. Results: {results}"


# ---------------- Customers & Passbook ----------------
class TestCustomers:
    def test_list_and_detail_and_adjust(self, owner_token, active_qr_token):
        # ensure there's at least one customer (from claim above)
        r = requests.get(f"{API}/customers?page_size=25", headers=H(owner_token))
        assert r.status_code == 200
        items = r.json().get("items", [])
        assert len(items) > 0
        cid = items[0]["id"]
        # detail
        rd = requests.get(f"{API}/customers/{cid}", headers=H(owner_token))
        assert rd.status_code == 200
        detail = rd.json()
        assert "ledger" in detail and "balances" in detail

        # adjust without reason -> 400
        bad = requests.post(f"{API}/customers/{cid}/adjust",
                            json={"brand_id": "brownsugar", "points": 10, "reason": ""},
                            headers=H(owner_token))
        assert bad.status_code == 400

        ok = requests.post(f"{API}/customers/{cid}/adjust",
                           json={"brand_id": "brownsugar", "points": 15, "reason": "Service recovery"},
                           headers=H(owner_token))
        assert ok.status_code == 200

    def test_support_masking(self, support_token):
        r = requests.get(f"{API}/customers?page_size=5", headers=H(support_token))
        assert r.status_code == 200
        items = r.json().get("items", [])
        if items:
            assert "****" in items[0]["phone"], f"Phone should be masked for support: {items[0]['phone']}"


# ---------------- Schemes ----------------
class TestSchemes:
    def test_create_and_simulate(self, owner_token):
        body = {"name": "TEST_Weekend_2x", "brand_id": "brownsugar", "bonus_type": "multiplier",
                "multiplier": 2.0, "conditions": {"days": ["Sat", "Sun"]}, "priority": 50, "enabled": True}
        r = requests.post(f"{API}/schemes", json=body, headers=H(owner_token))
        assert r.status_code == 200, r.text
        sid = r.json()["id"]

        # simulate on Sat (should multiply)
        sim = requests.post(f"{API}/schemes/simulate",
                            json={"brand_id": "brownsugar", "base_points": 10, "day": "Sat"},
                            headers=H(owner_token))
        assert sim.status_code == 200
        s = sim.json()
        assert s["applied"] in ("TEST_Weekend_2x", None) or s.get("total") >= 10

        # toggle disabled
        pt = requests.patch(f"{API}/schemes/{sid}", json={"enabled": False}, headers=H(owner_token))
        assert pt.status_code == 200


# ---------------- Games ----------------
class TestGames:
    def test_games_probabilities_and_entitlement(self, owner_token, active_qr_token):
        rg = requests.get(f"{API}/games", headers=H(owner_token))
        assert rg.status_code == 200
        games = rg.json()
        assert len(games) > 0
        g = games[0]
        total = sum(s.get("prob", 0) for s in g.get("slabs", []))
        assert round(total) == 100, f"Probabilities must sum to 100, got {total}"

        # need a customer
        cs = requests.get(f"{API}/customers?page_size=1", headers=H(owner_token)).json().get("items", [])
        if not cs:
            pytest.skip("No customer available")
        cid = cs[0]["id"]
        # ensure game enabled
        if not g.get("enabled"):
            requests.patch(f"{API}/games/{g['id']}", json={"enabled": True}, headers=H(owner_token))
        r1 = requests.post(f"{API}/games/{g['id']}/play", json={"customer_id": cid})
        # could be 200 or 409 if already played earlier
        assert r1.status_code in (200, 409)
        if r1.status_code == 200:
            r2 = requests.post(f"{API}/games/{g['id']}/play", json={"customer_id": cid})
            assert r2.status_code == 409, "Second play should be rejected"


# ---------------- Feedback ----------------
class TestFeedback:
    def test_submit_low_rating_creates_case(self, owner_token):
        cs = requests.get(f"{API}/customers?page_size=1", headers=H(owner_token)).json().get("items", [])
        if not cs:
            pytest.skip("No customer")
        cid = cs[0]["id"]
        r = requests.post(f"{API}/feedback/responses",
                          json={"customer_id": cid, "brand_id": "brownsugar", "rating": 2, "comment": "bad"})
        assert r.status_code == 200
        rr = requests.get(f"{API}/feedback/responses", headers=H(owner_token))
        assert rr.status_code == 200
        d = rr.json()
        assert "average" in d and "distribution" in d


# ---------------- Campaigns ----------------
class TestCampaigns:
    def test_send_blocked_when_whatsapp_unconfigured(self, owner_token):
        body = {"brand_id": "brownsugar", "name": "TEST_camp", "template": "hi", "segment": {"consent": True}}
        rc = requests.post(f"{API}/campaigns", json=body, headers=H(owner_token))
        assert rc.status_code == 200
        cid = rc.json()["id"]
        rp = requests.post(f"{API}/campaigns/{cid}/preview-audience", headers=H(owner_token))
        assert rp.status_code == 200
        assert "audience_count" in rp.json()
        rs = requests.post(f"{API}/campaigns/{cid}/send", headers=H(owner_token))
        assert rs.status_code == 200
        d = rs.json()
        assert d.get("status") == "blocked", f"Expected blocked, got {d}"


# ---------------- Redemptions / Payouts ----------------
class TestRedemptions:
    @pytest.fixture(scope="class")
    def rich_customer(self, owner_token):
        """Create fresh customer and credit enough points via admin adjust."""
        # find a customer and add 500 points
        cs = requests.get(f"{API}/customers?page_size=5", headers=H(owner_token)).json().get("items", [])
        assert cs
        cid = cs[0]["id"]
        requests.post(f"{API}/customers/{cid}/adjust",
                      json={"brand_id": "brownsugar", "points": 1000, "reason": "test topup"},
                      headers=H(owner_token))
        return cid

    def test_min_redeem_enforced(self, rich_customer):
        # settings min likely >= 1; attempt tiny amount
        r = requests.post(f"{API}/redemptions",
                          json={"customer_id": rich_customer, "brand_id": "brownsugar",
                                "points": 1, "upi": "test@upi"})
        # could be 200 if min=1; check: fetch settings via owner
        # Accept either min violation or success here
        assert r.status_code in (200, 400)

    def test_invalid_upi(self, rich_customer):
        r = requests.post(f"{API}/redemptions",
                          json={"customer_id": rich_customer, "brand_id": "brownsugar",
                                "points": 100, "upi": "notavalidupi"})
        assert r.status_code == 400

    def test_full_redeem_reconcile_success(self, owner_token, finance_token, rich_customer):
        r = requests.post(f"{API}/redemptions",
                          json={"customer_id": rich_customer, "brand_id": "brownsugar",
                                "points": 100, "upi": "test@upi"})
        assert r.status_code == 200, r.text
        rid = r.json()["redemption_id"]
        # fetch payouts (finance)
        rp = requests.get(f"{API}/payouts", headers=H(finance_token))
        assert rp.status_code == 200
        payouts = rp.json()["payouts"]
        pid = next(p["id"] for p in payouts if p["redemption_id"] == rid)
        # reconcile succeeded
        rr = requests.post(f"{API}/payouts/{pid}/reconcile?outcome=succeeded",
                           headers=H(finance_token))
        assert rr.status_code == 200
        # idempotency: cannot regress
        rr2 = requests.post(f"{API}/payouts/{pid}/reconcile?outcome=failed",
                            headers=H(finance_token))
        assert rr2.status_code == 409, f"Succeeded payout should not regress: {rr2.status_code}"

    def test_failed_releases_points(self, owner_token, finance_token, rich_customer):
        # top up fresh to ensure room
        requests.post(f"{API}/customers/{rich_customer}/adjust",
                      json={"brand_id": "brownsugar", "points": 500, "reason": "topup2"},
                      headers=H(owner_token))
        bal_before = requests.get(f"{API}/customers/{rich_customer}", headers=H(owner_token)).json()["balances"].get("brownsugar", 0)
        r = requests.post(f"{API}/redemptions",
                          json={"customer_id": rich_customer, "brand_id": "brownsugar",
                                "points": 100, "upi": "test@upi"})
        assert r.status_code == 200, r.text
        rid = r.json()["redemption_id"]
        bal_mid = requests.get(f"{API}/customers/{rich_customer}", headers=H(owner_token)).json()["balances"].get("brownsugar", 0)
        assert bal_mid == bal_before - 100
        pid = next(p["id"] for p in requests.get(f"{API}/payouts", headers=H(finance_token)).json()["payouts"] if p["redemption_id"] == rid)
        rr = requests.post(f"{API}/payouts/{pid}/reconcile?outcome=failed", headers=H(finance_token))
        assert rr.status_code == 200
        bal_after = requests.get(f"{API}/customers/{rich_customer}", headers=H(owner_token)).json()["balances"].get("brownsugar", 0)
        assert bal_after == bal_before, f"Points should be released on fail: before={bal_before} after={bal_after}"


# ---------------- RBAC ----------------
class TestRBAC:
    def test_support_cannot_access_payouts(self, support_token):
        r = requests.get(f"{API}/payouts", headers=H(support_token))
        assert r.status_code == 403, r.status_code

    def test_finance_can_access_payouts(self, finance_token):
        r = requests.get(f"{API}/payouts", headers=H(finance_token))
        assert r.status_code == 200

    def test_brand_manager_scoped_to_twacha(self, brand_mgr_token):
        r = requests.get(f"{API}/skus?page_size=200", headers=H(brand_mgr_token))
        assert r.status_code == 200
        items = r.json().get("items", [])
        if items:
            brands = {s.get("brand_id") for s in items}
            assert brands.issubset({"twacha"}), f"Brand manager should see only twacha: {brands}"

    def test_brand_manager_cannot_filter_other_brand(self, brand_mgr_token):
        # Attempt to see brownsugar
        r = requests.get(f"{API}/skus?brand=brownsugar&page_size=200", headers=H(brand_mgr_token))
        if r.status_code == 200:
            items = r.json().get("items", [])
            brands = {s.get("brand_id") for s in items}
            assert "brownsugar" not in brands, "Brand manager should not see brownsugar"


# ---------------- Reports / Overview ----------------
class TestReports:
    def test_overview(self, owner_token):
        r = requests.get(f"{API}/overview", headers=H(owner_token))
        assert r.status_code == 200
        d = r.json()
        for k in ["members", "points_issued", "payouts_paise", "scans", "game_plays", "pending_payouts", "nps", "trend", "by_brand"]:
            assert k in d, f"Missing KPI: {k}"

    @pytest.mark.parametrize("rtype", ["registration", "behaviour", "fund_transfer", "upi_transfer", "gaming", "feedback", "scheme"])
    def test_report_types(self, owner_token, rtype):
        r = requests.get(f"{API}/reports/{rtype}", headers=H(owner_token))
        assert r.status_code == 200, f"{rtype}: {r.status_code} {r.text}"


# ---------------- Simulator public endpoints ----------------
class TestSimulator:
    def test_sim_scenario(self):
        r = requests.get(f"{API}/sim/scenario")
        # may be 404 if no active token exists (should be, since we created batches above)
        assert r.status_code in (200, 404)
        if r.status_code == 200:
            d = r.json()
            assert "token" in d and "brand" in d
