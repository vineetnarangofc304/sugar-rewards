"""ISOLATED offline test for BrownSugar Doc points 2-5.

Safety gate: this script blocks ALL sockets (no outbound network / no DB) and
sets fake env BEFORE importing any module, then imports ONLY `report_logic`
(stdlib-only). It never imports `server`, `core`, motor, or any startup hook.
Run: `python tests/test_doc_points.py` from /app/backend.
"""
import os
import sys
import socket

# --- deny ALL network/DB before importing app modules ---
os.environ["MONGO_URL"] = "mongodb://DENY-no-such-host:0"
os.environ["DB_NAME"] = "fake_isolated"

_REAL_SOCKET = socket.socket


def _blocked(*a, **k):
    raise RuntimeError("NETWORK/DB ACCESS DENIED during isolated test")


socket.socket = _blocked
socket.create_connection = _blocked

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Prove no app/db module sneaks in
import report_logic as R  # noqa: E402

assert "core" not in sys.modules, "core (db client) must NOT be imported"
assert "motor" not in sys.modules, "motor must NOT be imported"
assert "server" not in sys.modules, "server (startup hooks) must NOT be imported"

PASS = []


def ok(name):
    PASS.append(name)
    print(f"  PASS  {name}")


# ---- synthetic fixtures (two brands = two tenants) ----
CUSTS = [
    {"id": "c1", "name": "Aisha Khan", "phone": "+919812345678", "brands": ["brownsugar"], "city": "Mumbai", "created_at": "2026-01-02"},
    {"id": "c2", "name": "Rohan Gupta", "phone": "+919899999999", "brands": ["twacha"], "city": "Delhi", "created_at": "2026-01-03"},
]
LEDGER = [
    {"customer_id": "c1", "brand_id": "brownsugar", "points": 20, "at": "2026-01-02"},
    {"customer_id": "c1", "brand_id": "brownsugar", "points": 10, "at": "2026-01-04"},
    {"customer_id": "c1", "brand_id": "brownsugar", "points": -25, "at": "2026-01-05"},
    {"customer_id": "c2", "brand_id": "twacha", "points": 50, "at": "2026-01-03"},
]
CLAIMS = [
    {"customer_id": "c1", "brand_id": "brownsugar", "at": "2026-01-04"},
    {"customer_id": "c1", "brand_id": "brownsugar", "at": "2026-01-02"},
]
PLAYS = [{"customer_id": "c1", "brand_id": "brownsugar"}]
PAYOUTS = [
    {"customer_id": "c1", "brand_id": "brownsugar", "amount_paise": 500, "status": "succeeded"},
    {"customer_id": "c1", "brand_id": "brownsugar", "amount_paise": 300, "status": "processing"},
    {"customer_id": "c2", "brand_id": "twacha", "amount_paise": 1250, "status": "failed"},
]


def test_earned_burned_balance():
    e, b, bal = R.earned_burned_balance([x for x in LEDGER if x["customer_id"] == "c1"])
    assert (e, b, bal) == (30, 25, 5), (e, b, bal)
    ok("ledger earned/burned/balance uses signed points (30/25/5)")


def test_registration_rows():
    rows = R.build_registration_rows(CUSTS, LEDGER, masked=False)
    r1 = next(r for r in rows if r["customer_id"] == "c1")
    assert r1["name"] == "Aisha Khan" and r1["mobile"] == "+919812345678"
    assert r1["registration_brand"] is None and r1["registration_brand_status"] == "pending_definition"
    assert r1["brands_joined"] == ["brownsugar"] and r1["city"] == "Mumbai"
    assert (r1["total_earned"], r1["total_burned"], r1["balance"]) == (30, 25, 5)
    ok("registration: name/mobile/brand/city/earned/burned/balance present")


def test_registration_masking():
    rows = R.build_registration_rows(CUSTS, LEDGER, masked=True)
    r1 = next(r for r in rows if r["customer_id"] == "c1")
    assert r1["mobile"] == "+91****78", r1["mobile"]
    ok("registration: support masking preserved on mobile")


def test_brand_scoping_registration():
    # caller scoped to brownsugar only -> endpoint passes only brownsugar customers+ledger
    bs_custs = [c for c in CUSTS if "brownsugar" in c["brands"]]
    bs_ledger = [l for l in LEDGER if l["brand_id"] == "brownsugar"]
    rows = R.build_registration_rows(bs_custs, bs_ledger, masked=False)
    assert {r["customer_id"] for r in rows} == {"c1"}, "twacha customer must NOT leak into brownsugar scope"
    ok("cross-tenant negative: twacha customer absent from brownsugar-scoped registration")


def test_behaviour_rows():
    rows = R.build_behaviour_rows(CUSTS, CLAIMS, LEDGER, PLAYS, masked=False)
    r1 = next(r for r in rows if r["customer_id"] == "c1")
    assert r1["scans"] == 2 and r1["points_earned"] == 30 and r1["games_played"] == 1
    assert r1["last_activity"] == "2026-01-04"
    ok("behaviour: per-customer scans/points/games/last-activity")


def test_fund_transfer_customerwise():
    rows = R.build_fund_transfer_rows(CUSTS, PAYOUTS, masked=True)
    r1 = next(r for r in rows if r["customer_id"] == "c1")
    assert r1["total_transferred_paise"] == 500 and r1["succeeded"] == 1 and r1["processing"] == 1
    assert r1["mobile"] == "+91****78"
    assert all("status" not in r for r in rows), "must be customer-wise, not transfer-action rows"
    ok("fund transfer: customer-wise totals (not transfer actions) + masking")


def test_add_sku_happy():
    doc = R.build_new_sku({"brand_id": "brownsugar", "name": "Glow Serum 30ml", "reward_points": 15, "mrp_rupees": 499},
                          ["brownsugar", "twacha"], None, [])
    assert doc["stable_key"] == "MANUAL::brownsugar::GLOW SERUM 30ML"
    assert doc["reward_points"] == 15 and doc["mrp_paise"] == 49900 and doc["status"] == "draft"
    ok("add SKU: schema built, stable_key + mrp paise correct")


def test_add_sku_dedupe():
    existing = [{"stable_key": "MANUAL::brownsugar::GLOW SERUM 30ML", "name": "Glow Serum 30ml"}]
    try:
        R.build_new_sku({"brand_id": "brownsugar", "name": "glow  serum 30ML"}, ["brownsugar"], None, existing)
        assert False, "duplicate should raise"
    except R.SkuValidationError as e:
        assert e.status == 409
    ok("add SKU: dedupe rejects case/space-insensitive duplicate (409)")


def test_add_sku_permissions():
    try:
        R.build_new_sku({"brand_id": "soguud", "name": "X"}, ["brownsugar", "soguud"], ["twacha"], [])
        assert False, "cross-brand should raise"
    except R.SkuValidationError as e:
        assert e.status == 403
    ok("add SKU: brand_manager cannot add to unassigned brand (403) - no widening")


def test_add_sku_validation():
    for body, st in [({"brand_id": "nope", "name": "X"}, 400),
                     ({"brand_id": "brownsugar", "name": ""}, 400),
                     ({"brand_id": "brownsugar", "name": "Y", "reward_points": -5}, 400)]:
        try:
            R.build_new_sku(body, ["brownsugar"], None, [])
            assert False
        except R.SkuValidationError as e:
            assert e.status == st, (body, e.status)
    ok("add SKU: validation (bad brand / empty name / negative points -> 400)")


def test_qr_csv():
    batch = {"id": "b1", "sku_name": "Glow Serum"}
    tokens = [{"token": "QR-1", "batch_id": "b1", "brand_id": "brownsugar", "base_reward_points": 20, "status": "active", "claimed_at": ""}]
    csvtext = R.tokens_to_csv(batch, tokens)
    lines = csvtext.strip().splitlines()
    assert lines[0].startswith("serial_no,qr_payload,claim_message,batch_id,brand_id")
    assert "QR-1" in lines[1] and "Glow Serum" in lines[1]
    assert len(lines) == 2, "export reflects EXISTING tokens only, generates none"
    ok("QR export: printer-usable CSV of existing tokens (no generation)")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    print(f"Running {len(tests)} ISOLATED tests (sockets blocked, no DB/app import)...")
    failed = 0
    for t in tests:
        try:
            t()
        except Exception as e:
            failed += 1
            print(f"  FAIL  {t.__name__}: {e}")
    print(f"\n{len(PASS)}/{len(tests)} passed, {failed} failed")
    sys.exit(1 if failed else 0)
