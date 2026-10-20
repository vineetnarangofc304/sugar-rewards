"""Live (preview DB) tests for doc points 1-5: overview<->reports parity, customer-wise reports,
RBAC/masking, Add-SKU validation + write path (TEST_QA_ prefix), QR batch CSV export (draft batch only).
SAFETY: no rewards/claims/redemptions/payouts/games/feedback/campaigns/deletes/user changes."""
import os
import uuid
import concurrent.futures as cf
import requests
import pytest

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    with open("/app/frontend/.env") as fh:
        for ln in fh:
            if ln.startswith("REACT_APP_BACKEND_URL="):
                BASE_URL = ln.split("=", 1)[1].strip().rstrip("/")
API = BASE_URL + "/api"
RUN = uuid.uuid4().hex[:6].upper()
CREDS = {
    "admin": ("vineetnarangofc@gmail.com", "Sugar@Rewards2026"),
    "support": ("sam.support@tagnpay.app", "Demo@2026"),
    "brand": ("neha.brand@tagnpay.app", "Demo@2026"),
}
REPORTS = ["registration", "points_issued", "behaviour", "fund_transfer", "upi_transfer", "gaming", "feedback", "scheme"]


@pytest.fixture(scope="module")
def tok():
    out = {}
    for k, (e, p) in CREDS.items():
        r = requests.post(f"{API}/auth/login", json={"email": e, "password": p}, timeout=30)
        assert r.status_code == 200, r.text
        out[k] = r.json()["access_token"]
    return out


def H(t):
    return {"Authorization": f"Bearer {t}"}


def get(t, path):
    return requests.get(f"{API}{path}", headers=H(t), timeout=60)


def post_sku(t, body):
    return requests.post(f"{API}/skus", headers=H(t), json=body, timeout=30)


@pytest.fixture(scope="module")
def brands(tok):
    return [b["id"] for b in get(tok["admin"], "/brands").json()]


# ---- Point 1: overview vs points_issued / registration parity ----
@pytest.mark.parametrize("brand", ["ALL", "brownsugar", "twacha"])
def test_points_issued_parity(tok, brand):
    q = "" if brand == "ALL" else f"?brand={brand}"
    ov = get(tok["admin"], f"/overview{q}").json()
    rp = get(tok["admin"], f"/reports/points_issued{q}").json()
    assert rp["total_points_issued"] == ov["points_issued"], (rp["total_points_issued"], ov["points_issued"])
    assert sum(r["total_issued"] for r in rp["customers"]) == rp["total_points_issued"]
    for r in rp["customers"]:
        assert r["total_issued"] == r["scan_points"] + r["scheme_bonus_points"] + r["game_points"] + r["adjustment_points"]


@pytest.mark.parametrize("brand", ["ALL", "brownsugar", "twacha"])
def test_members_parity(tok, brand):
    q = "" if brand == "ALL" else f"?brand={brand}"
    ov = get(tok["admin"], f"/overview{q}").json()
    rg = get(tok["admin"], f"/reports/registration{q}").json()
    assert len(rg["customers"]) == ov["members"] == rg["group_customers"]
    for r in rg["customers"]:
        assert r["registration_brand"] is None and r["registration_brand_status"] == "pending_definition"
        assert r["balance"] == r["total_earned"] - r["total_burned"]


# ---- Point 5: every report customer-wise; masking; RBAC ----
@pytest.mark.parametrize("rtype", REPORTS)
def test_reports_customerwise(tok, rtype):
    d = get(tok["admin"], f"/reports/{rtype}").json()
    rows = d["rows"] if rtype == "upi_transfer" else d["customers"]
    assert isinstance(rows, list)
    for r in rows:
        assert "name" in r and "mobile" in r and "customer_id" in r
    s = get(tok["support"], f"/reports/{rtype}").json()
    srows = s["rows"] if rtype == "upi_transfer" else s["customers"]
    for r in srows:
        if r.get("mobile"):
            assert "****" in r["mobile"], r["mobile"]


@pytest.mark.parametrize("rtype", REPORTS)
def test_reports_brand_manager_scope(tok, rtype):
    assert get(tok["brand"], f"/reports/{rtype}?brand=brownsugar").status_code == 403
    d = get(tok["brand"], f"/reports/{rtype}").json()
    rows = d["rows"] if rtype == "upi_transfer" else d["customers"]
    for r in rows:
        for b in (r.get("brands") or r.get("brands_joined") or ([r["brand_id"]] if r.get("brand_id") else [])):
            if rtype != "registration":
                assert b == "twacha", (rtype, b)


# ---- Point 2: Add SKU validation + create ----
BAD = [
    ({"mrp_rupees": -1}, 400), ({"mrp_rupees": "abc"}, 400), ({"reward_points": "10"}, 400),
    ({"reward_points": 1.5}, 400), ({"mrp_rupees": 10.123}, 400), ({"name": "A"}, 400),
    ({"brand_id": "nope_brand"}, 400), ({"display_code": "bad code!"}, 400), ({"reward_points": -3}, 400),
]


@pytest.mark.parametrize("patch,code", BAD)
def test_sku_validation(tok, patch, code):
    body = {"brand_id": "brownsugar", "name": f"TEST_QA_Bad {RUN}", **patch}
    r = post_sku(tok["admin"], body)
    assert r.status_code == code, (patch, r.status_code, r.text)


def test_sku_create_and_dedupe(tok):
    name = f"TEST_QA_Serum {RUN}"
    r = post_sku(tok["admin"], {"brand_id": "brownsugar", "name": name, "mrp_rupees": 499.5,
                                "reward_points": 20, "display_code": f"TQA-{RUN}"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == "draft" and d["mrp_paise"] == 49950 and d["reward_points"] == 20
    assert d["display_code"] == f"TQA-{RUN}" and "_id" not in d
    # persisted
    found = get(tok["admin"], f"/skus?brand=brownsugar&search=TEST_QA_Serum%20{RUN}").json()["items"]
    assert any(s["id"] == d["id"] for s in found)
    # duplicate name: case/space-insensitive
    r2 = post_sku(tok["admin"], {"brand_id": "brownsugar", "name": f"  test_qa_serum   {RUN.lower()} "})
    assert r2.status_code == 409, r2.text
    # duplicate code
    r3 = post_sku(tok["admin"], {"brand_id": "brownsugar", "name": f"TEST_QA_Other {RUN}", "display_code": f"tqa-{RUN}"})
    assert r3.status_code == 409, r3.text
    # same name different brand allowed
    r4 = post_sku(tok["admin"], {"brand_id": "twacha", "name": name})
    assert r4.status_code == 200, r4.text


def test_sku_concurrent_double_post(tok):
    body = {"brand_id": "brownsugar", "name": f"TEST_QA_Concurrent {RUN}", "reward_points": 5}
    with cf.ThreadPoolExecutor(4) as ex:
        codes = [f.result().status_code for f in [ex.submit(post_sku, tok["admin"], body) for _ in range(4)]]
    assert codes.count(200) == 1, codes
    items = get(tok["admin"], f"/skus?brand=brownsugar&search=TEST_QA_Concurrent%20{RUN}").json()["items"]
    assert len(items) == 1


def test_sku_concurrent_same_code_different_names(tok):
    code = f"TQC-{RUN}"
    bodies = [{"brand_id": "brownsugar", "name": f"TEST_QA_Code{i} {RUN}", "display_code": code} for i in range(4)]
    with cf.ThreadPoolExecutor(4) as ex:
        codes = [f.result().status_code for f in [ex.submit(post_sku, tok["admin"], b) for b in bodies]]
    items = get(tok["admin"], f"/skus?brand=brownsugar&search={code}").json()["items"]
    assert len([s for s in items if s["display_code"] == code]) == 1, (codes, len(items))


def test_sku_brand_manager_cross_brand(tok):
    assert post_sku(tok["brand"], {"brand_id": "brownsugar", "name": f"TEST_QA_X {RUN}"}).status_code == 403


# ---- Point 3: QR export ----
def test_qr_export_existing_batches(tok):
    batches = get(tok["admin"], "/qr/batches").json()
    assert batches
    for b in batches[:6]:
        r = get(tok["admin"], f"/qr/batches/{b['id']}/export")
        assert r.status_code == 200, (b["id"], r.status_code, r.text[:200])
        lines = r.text.lstrip("\ufeff").strip().splitlines()
        assert lines[0] == "serial_no,qr_payload,claim_message,batch_id,brand_id,sku_code,sku_name,base_reward_points,status,claimed_at"
        assert len(lines) - 1 == b["quantity"] == int(r.headers["X-Row-Count"]) == int(r.headers["X-Expected-Count"])


def test_qr_export_brand_manager_forbidden(tok):
    batches = get(tok["admin"], "/qr/batches").json()
    foreign = next((b for b in batches if b["brand_id"] != "twacha"), None)
    if not foreign:
        pytest.skip("no foreign batch")
    assert get(tok["brand"], f"/qr/batches/{foreign['id']}/export").status_code == 403


def test_qr_draft_batch_1500_export_no_truncation(tok):
    sku = post_sku(tok["admin"], {"brand_id": "brownsugar", "name": f"TEST_QA_QRSku {RUN}", "reward_points": 10}).json()
    over = requests.post(f"{API}/qr/batches", headers=H(tok["admin"]), timeout=60,
                         json={"brand_id": "brownsugar", "sku_id": sku["id"], "quantity": 5001, "base_reward_points": 10})
    assert over.status_code in (400, 422)
    r = requests.post(f"{API}/qr/batches", headers=H(tok["admin"]), timeout=120,
                      json={"brand_id": "brownsugar", "sku_id": sku["id"], "quantity": 1500, "base_reward_points": 10})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["status"] == "draft"
    ex = get(tok["admin"], f"/qr/batches/{b['id']}/export")
    assert ex.status_code == 200
    lines = ex.text.lstrip("\ufeff").strip().splitlines()
    assert len(lines) - 1 == 1500 and ex.headers["X-Row-Count"] == "1500"
    payloads = {ln.split(",")[1] for ln in lines[1:]}
    assert len(payloads) == 1500
    assert all(ln.split(",")[8] == "inactive" for ln in lines[1:])
    # export generates nothing: second export identical set
    ex2 = get(tok["admin"], f"/qr/batches/{b['id']}/export")
    assert {ln.split(",")[1] for ln in ex2.text.lstrip("\ufeff").strip().splitlines()[1:]} == payloads


def test_regression_lists(tok):
    for p in ("/overview", "/skus", "/qr/batches", "/customers", "/brands"):
        assert get(tok["admin"], p).status_code == 200, p
