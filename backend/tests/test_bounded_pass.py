"""Backend regression test for BrownSugar bounded pass (doc points 1-5).
SAFETY: READ-ONLY. No successful SKU/QR/claim/payout creation. Only
negative/permission paths for /skus; read-only for reports, overview, QR export.
"""
import os
import requests
import pytest

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    # fallback to frontend .env since backend tests use external URL
    with open("/app/frontend/.env") as fh:
        for ln in fh:
            if ln.startswith("REACT_APP_BACKEND_URL="):
                BASE_URL = ln.split("=", 1)[1].strip().rstrip("/")

API = BASE_URL + "/api"

CREDS = {
    "super_admin": ("vineetnarangofc@gmail.com", "Sugar@Rewards2026"),
    "finance":    ("priya.finance@tagnpay.app", "Demo@2026"),
    "brand":      ("neha.brand@tagnpay.app", "Demo@2026"),
    "support":    ("sam.support@tagnpay.app", "Demo@2026"),
}


def _login(email, pw):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    assert r.status_code == 200, (email, r.status_code, r.text)
    return r.json()["access_token"]


@pytest.fixture(scope="module")
def tokens():
    return {k: _login(*v) for k, v in CREDS.items()}


def H(tok):
    return {"Authorization": f"Bearer {tok}"}


# ---------- Overview (point 1) ----------
def test_overview_shape(tokens):
    r = requests.get(f"{API}/overview", headers=H(tokens["super_admin"]), timeout=30)
    assert r.status_code == 200
    d = r.json()
    for k in ("members", "points_issued", "payouts_paise", "scans", "game_plays", "nps"):
        assert k in d, k


# ---------- Registration (point 4) ----------
def test_registration_customerwise(tokens):
    r = requests.get(f"{API}/reports/registration", headers=H(tokens["super_admin"]), timeout=30)
    assert r.status_code == 200
    d = r.json()
    assert "customers" in d and isinstance(d["customers"], list)
    assert "group_customers" in d and "consented" in d and "by_brand" in d
    if d["customers"]:
        row = d["customers"][0]
        for k in ("name", "mobile", "registration_brand", "city",
                  "total_earned", "total_burned", "balance"):
            assert k in row, k
        assert row["registration_brand"] is None
        assert row["registration_brand_status"] == "pending_definition"
        assert isinstance(row["brands_joined"], list)
        assert row["balance"] == row["total_earned"] - row["total_burned"]


def test_registration_support_masking(tokens):
    r = requests.get(f"{API}/reports/registration", headers=H(tokens["support"]), timeout=30)
    assert r.status_code == 200
    rows = r.json().get("customers", [])
    if rows:
        for row in rows:
            if row.get("mobile"):
                assert "****" in row["mobile"], row["mobile"]
                break


# ---------- Behaviour (point 5a) ----------
def test_behaviour_customerwise(tokens):
    r = requests.get(f"{API}/reports/behaviour", headers=H(tokens["super_admin"]), timeout=30)
    assert r.status_code == 200
    d = r.json()
    assert "customers" in d and isinstance(d["customers"], list)
    if d["customers"]:
        row = d["customers"][0]
        for k in ("scans", "points_earned", "games_played", "last_activity"):
            assert k in row, k


def test_behaviour_support_masking(tokens):
    r = requests.get(f"{API}/reports/behaviour", headers=H(tokens["support"]), timeout=30)
    assert r.status_code == 200
    rows = r.json().get("customers", [])
    if rows:
        assert any("****" in (row.get("mobile") or "") for row in rows if row.get("mobile"))


# ---------- Fund transfer (point 5b) ----------
def test_fund_transfer_customerwise(tokens):
    r = requests.get(f"{API}/reports/fund_transfer", headers=H(tokens["super_admin"]), timeout=30)
    assert r.status_code == 200
    d = r.json()
    assert "customers" in d
    if d["customers"]:
        row = d["customers"][0]
        for k in ("total_transferred_paise", "succeeded", "processing", "failed"):
            assert k in row, k
        # must NOT be transaction-row shape
        assert "status" not in row and "utr" not in row


def test_upi_transfer_transaction_rows(tokens):
    r = requests.get(f"{API}/reports/upi_transfer", headers=H(tokens["super_admin"]), timeout=30)
    assert r.status_code == 200
    d = r.json()
    assert "rows" in d


def test_upi_support_masking(tokens):
    r = requests.get(f"{API}/reports/upi_transfer", headers=H(tokens["support"]), timeout=30)
    assert r.status_code == 200
    rows = r.json().get("rows", [])
    for row in rows:
        if row.get("upi"):
            assert "****" in row["upi"]


# ---------- Gaming / Feedback / Scheme regression ----------
def test_gaming_report(tokens):
    r = requests.get(f"{API}/reports/gaming", headers=H(tokens["super_admin"]), timeout=30)
    assert r.status_code == 200
    for k in ("plays", "wins", "no_wins", "prize_points"):
        assert k in r.json()


def test_feedback_report(tokens):
    r = requests.get(f"{API}/reports/feedback", headers=H(tokens["super_admin"]), timeout=30)
    assert r.status_code == 200
    for k in ("responses", "average", "distribution"):
        assert k in r.json()


def test_scheme_report(tokens):
    r = requests.get(f"{API}/reports/scheme", headers=H(tokens["super_admin"]), timeout=30)
    assert r.status_code == 200
    assert "schemes" in r.json()


# ---------- QR export (point 3) ----------
def test_qr_export_csv(tokens):
    batches = requests.get(f"{API}/qr/batches", headers=H(tokens["super_admin"]), timeout=30).json()
    assert batches, "need at least 1 existing batch (seeded demo)"
    b = batches[0]
    tokens_list = requests.get(f"{API}/qr/batches/{b['id']}/tokens",
                               headers=H(tokens["super_admin"]), timeout=30).json()
    r = requests.get(f"{API}/qr/batches/{b['id']}/export",
                     headers=H(tokens["super_admin"]), timeout=30)
    assert r.status_code == 200
    assert r.headers.get("content-type", "").startswith("text/csv")
    assert "attachment" in r.headers.get("content-disposition", "").lower()
    lines = r.text.strip().splitlines()
    assert lines[0].lstrip("\ufeff") == "serial_no,qr_payload,claim_message,batch_id,brand_id,sku_code,sku_name,base_reward_points,status,claimed_at"
    # row count equals batch quantity (all tokens, no truncation)
    assert len(lines) - 1 == b["quantity"], (len(lines) - 1, b["quantity"])


def test_qr_export_rbac_cross_brand(tokens):
    batches = requests.get(f"{API}/qr/batches", headers=H(tokens["super_admin"]), timeout=30).json()
    # pick a non-TWACHA batch
    foreign = next((b for b in batches if b["brand_id"] != "twacha"), None)
    if not foreign:
        pytest.skip("no non-twacha batch to test cross-brand rejection")
    r = requests.get(f"{API}/qr/batches/{foreign['id']}/export",
                     headers=H(tokens["brand"]), timeout=30)
    assert r.status_code == 403


# ---------- Add-SKU REJECTION-ONLY (point 2) ----------
def test_sku_add_unauthenticated():
    r = requests.post(f"{API}/skus",
                      json={"brand_id": "brownsugar", "name": "TEST_Reject"},
                      timeout=30)
    assert r.status_code in (401, 403)


def test_sku_add_unknown_brand(tokens):
    r = requests.post(f"{API}/skus", headers=H(tokens["super_admin"]),
                      json={"brand_id": "no_such_brand_xyz", "name": "TEST_Reject"},
                      timeout=30)
    assert r.status_code == 400


def test_sku_add_empty_name(tokens):
    r = requests.post(f"{API}/skus", headers=H(tokens["super_admin"]),
                      json={"brand_id": "brownsugar", "name": "   "},
                      timeout=30)
    assert r.status_code == 400


def test_sku_add_negative_points(tokens):
    r = requests.post(f"{API}/skus", headers=H(tokens["super_admin"]),
                      json={"brand_id": "brownsugar", "name": "TEST_NegPts", "reward_points": -5},
                      timeout=30)
    assert r.status_code == 400


def test_sku_add_duplicate(tokens):
    # grab an existing brownsugar SKU name
    r = requests.get(f"{API}/skus?brand=brownsugar&page_size=1",
                     headers=H(tokens["super_admin"]), timeout=30)
    assert r.status_code == 200
    items = r.json().get("items") or []
    if not items:
        pytest.skip("no existing SKU to dedupe against")
    existing_name = items[0]["name"]
    r = requests.post(f"{API}/skus", headers=H(tokens["super_admin"]),
                      json={"brand_id": "brownsugar", "name": existing_name},
                      timeout=30)
    assert r.status_code == 409, (r.status_code, r.text)


def test_sku_add_brand_manager_cross_brand(tokens):
    # neha is scoped to TWACHA; adding to brownsugar must 403
    r = requests.post(f"{API}/skus", headers=H(tokens["brand"]),
                      json={"brand_id": "brownsugar", "name": "TEST_ShouldNotCreate"},
                      timeout=30)
    assert r.status_code == 403


# ---------- Regression: product/batch/customer/redemption list endpoints ----------
def test_regression_lists(tokens):
    for path in ("/skus", "/qr/batches", "/customers", "/redemptions", "/brands"):
        r = requests.get(f"{API}{path}", headers=H(tokens["super_admin"]), timeout=30)
        assert r.status_code == 200, (path, r.status_code)
