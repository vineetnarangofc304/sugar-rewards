"""Seed program, brands, real 147-SKU workbook import, and labeled sandbox demo data."""
import json
import random
import hashlib
from pathlib import Path
from core import db, gen_id, iso, now_utc, hash_password, verify_password
import os

ROOT = Path(__file__).parent

BRANDS = [
    {"id": "brownsugar", "code": "BS", "name": "Brownsugar", "accent": "#9A3412", "bg_soft": "#FFF7ED",
     "tagline": "Nude & Earthy Everyday Luxury"},
    {"id": "twacha", "code": "TWC", "name": "TWACHA", "accent": "#15803D", "bg_soft": "#F0FDF4",
     "tagline": "Botanical Skin Science & Hydration"},
    {"id": "soguud", "code": "SOG", "name": "SOGUUD", "accent": "#D97706", "bg_soft": "#FEF3C7",
     "tagline": "Clean & Playful Daily Care"},
]
SHEET_BRAND = {"Sheet1": "brownsugar", "TWACHA": "twacha", "SOGUUD": "soguud"}


def _fingerprint(rec: dict) -> str:
    raw = f"{rec['sheet']}|{rec['s_no']}|{rec['sku_name_raw']}|{rec['brand_raw']}|{rec['category_raw']}|{rec['mrp']}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _stable_key(rec: dict) -> str:
    # Brownsugar uses the real SKU code; others use sheet + source row no + name.
    if rec.get("sku_code_raw"):
        return f"CODE::{str(rec['sku_code_raw']).strip()}"
    return f"ROW::{rec['sheet']}::{rec['s_no']}::{str(rec['sku_name_raw']).strip().upper()}"


async def seed_owner():
    email = os.environ["OWNER_EMAIL"]
    password = os.environ["OWNER_PASSWORD"]
    existing = await db.users.find_one({"email": email})
    if not existing:
        await db.users.insert_one({
            "id": gen_id(), "email": email, "password_hash": hash_password(password),
            "name": "Vineet Narang", "role": "super_admin", "brand_access": [],
            "title": "Owner / TagnPay Super Admin", "created_at": iso(),
        })
    elif not verify_password(password, existing["password_hash"]):
        await db.users.update_one({"email": email}, {"$set": {"password_hash": hash_password(password)}})

    # Supporting demo team members (idempotent)
    team = [
        ("priya.finance@tagnpay.app", "Priya Menon", "finance", []),
        ("arjun.ops@tagnpay.app", "Arjun Rao", "operations", []),
        ("neha.brand@tagnpay.app", "Neha Kapoor", "brand_manager", ["twacha"]),
        ("sam.support@tagnpay.app", "Sam Ali", "support", []),
    ]
    for em, nm, role, access in team:
        if not await db.users.find_one({"email": em}):
            await db.users.insert_one({
                "id": gen_id(), "email": em, "password_hash": hash_password("Demo@2026"),
                "name": nm, "role": role, "brand_access": access, "created_at": iso(),
            })


async def seed_brands():
    for b in BRANDS:
        if not await db.brands.find_one({"id": b["id"]}):
            await db.brands.insert_one({
                **b, "active": True, "welcome": f"Welcome to {b['name']} Rewards!",
                "default_reward_points": None, "created_at": iso(),
            })


async def import_skus(force: bool = False):
    data = json.loads((ROOT / "seed_skus.json").read_text())
    batch_id = gen_id()
    created, updated, review = 0, 0, 0
    proposed_counters = {"twacha": 0, "soguud": 0}
    for rec in data:
        brand_id = SHEET_BRAND[rec["sheet"]]
        key = _stable_key(rec)
        fp = _fingerprint(rec)
        name_raw = rec["sku_name_raw"] or ""
        name = name_raw.strip()
        cat_raw = rec["category_raw"]
        cat = (cat_raw or "").strip() or None
        category_needs_review = cat is None
        existing = await db.skus.find_one({"stable_key": key})
        # proposed code for brands without source codes
        if rec.get("sku_code_raw"):
            source_code = str(rec["sku_code_raw"]).strip()
            code_status = "supplied"
            display_code = source_code
        else:
            source_code = None
            if existing and existing.get("proposed_code"):
                display_code = existing["proposed_code"]
            else:
                proposed_counters[brand_id] = proposed_counters.get(brand_id, 0) + 1
                prefix = {"twacha": "TWC", "soguud": "SOG"}[brand_id]
                display_code = f"{prefix}-{proposed_counters[brand_id]:04d}"
            code_status = "proposed_awaiting_approval"

        doc = {
            "brand_id": brand_id,
            "sheet": rec["sheet"],
            "source_row": rec["s_no"],
            "stable_key": key,
            "fingerprint": fp,
            "import_batch_id": batch_id,
            "source_code": source_code,
            "proposed_code": None if code_status == "supplied" else display_code,
            "display_code": display_code,
            "code_status": code_status,
            "name_raw": name_raw,
            "name": name,
            "category_raw": cat_raw,
            "category": cat,
            "category_needs_review": category_needs_review,
            "reward_points": None,            # NULL for every product - never inferred from MRP
            "mrp_paise": int(round(float(rec["mrp"]) * 100)) if rec["mrp"] not in (None, "", "None") else None,
            "status": "draft",                # Draft / Needs configuration
            "updated_at": iso(),
        }
        if existing:
            if existing.get("fingerprint") != fp or force:
                await db.skus.update_one({"id": existing["id"]}, {"$set": {**doc}})
                updated += 1
        else:
            doc["id"] = gen_id()
            doc["created_at"] = iso()
            await db.skus.insert_one(doc)
            created += 1
        if category_needs_review:
            review += 1

    await db.import_batches.insert_one({
        "id": batch_id, "source_file": "Brownsugar Sku List.xlsx",
        "sheets": ["Sheet1", "TWACHA", "SOGUUD"],
        "total_rows": len(data), "created": created, "updated": updated,
        "points_pending": len(data), "codes_missing": sum(1 for r in data if not r.get("sku_code_raw")),
        "categories_needing_review": review, "at": iso(),
    })
    return {"created": created, "updated": updated}


DEMO_NAMES = ["Aisha Khan", "Rohan Gupta", "Meera Nair", "Vikram Shah", "Ananya Reddy",
              "Karan Mehta", "Diya Iyer", "Farhan Sheikh"]
CITIES = [("Mumbai", "Maharashtra"), ("Delhi", "Delhi"), ("Bengaluru", "Karnataka"),
          ("Pune", "Maharashtra"), ("Chennai", "Tamil Nadu")]


async def seed_demo():
    if await db.customers.find_one({"demo": True}):
        return
    brands = ["brownsugar", "twacha", "soguud"]
    skus = await db.skus.find({}).to_list(400)
    by_brand = {}
    for s in skus:
        by_brand.setdefault(s["brand_id"], []).append(s)

    # A labeled sandbox QR batch with frozen base reward so the consumer journey works
    for bid in brands:
        sku = by_brand[bid][0]
        batch = {
            "id": gen_id(), "brand_id": bid, "sku_id": sku["id"], "sku_name": sku["name"],
            "quantity": 50, "base_reward_points": 20, "reward_version": 1,
            "status": "active", "demo": True, "label": "Sandbox Demo Batch",
            "generated": 50, "claimed": 0, "created_at": iso(),
        }
        await db.qr_batches.insert_one(batch)
        tokens = []
        for i in range(50):
            tokens.append({
                "id": gen_id(), "batch_id": batch["id"], "brand_id": bid, "sku_id": sku["id"],
                "token": "DEMO-" + bid[:3].upper() + "-" + gen_id()[:10],
                "base_reward_points": 20, "status": "active", "demo": True, "created_at": iso(),
            })
        await db.qr_tokens.insert_many(tokens)

    for i, name in enumerate(DEMO_NAMES):
        bid = brands[i % 3]
        city, state = random.choice(CITIES)
        cust = {
            "id": gen_id(), "name": name, "phone": f"+9198{random.randint(10000000,99999999)}",
            "wa_id": gen_id()[:15], "language": random.choice(["en", "hi"]),
            "city": city, "state": state, "consent": True, "marketing_opt_in": i % 2 == 0,
            "demo": True, "brands": [bid], "created_at": iso(),
        }
        await db.customers.insert_one(cust)
        total = 0
        for _ in range(random.randint(2, 5)):
            sku = random.choice(by_brand[bid])
            base = 20
            bonus = random.choice([0, 0, 10, 20])
            total += base + bonus
            await db.ledger_entries.insert_one({
                "id": gen_id(), "customer_id": cust["id"], "brand_id": bid, "type": "earn_scan",
                "points": base, "ref_type": "qr_claim", "ref_id": gen_id(), "sku_id": sku["id"],
                "reason": f"Scan: {sku['name']}", "demo": True, "at": iso(),
            })
            if bonus:
                await db.ledger_entries.insert_one({
                    "id": gen_id(), "customer_id": cust["id"], "brand_id": bid, "type": "scheme_bonus",
                    "points": bonus, "ref_type": "scheme", "ref_id": gen_id(),
                    "reason": "Scheme bonus", "demo": True, "at": iso(),
                })
        # a couple of payouts
        if i % 3 == 0:
            amt_points = 80
            rid = gen_id()
            await db.ledger_entries.insert_one({
                "id": gen_id(), "customer_id": cust["id"], "brand_id": bid, "type": "redeem_reserve",
                "points": -amt_points, "ref_type": "redemption", "ref_id": rid,
                "reason": "Redemption reserve", "demo": True, "at": iso()})
            status = random.choice(["succeeded", "processing", "failed"])
            await db.redemptions.insert_one({
                "id": rid, "customer_id": cust["id"], "brand_id": bid, "points": amt_points,
                "amount_paise": amt_points * 25, "upi": f"{name.split()[0].lower()}@okaxis",
                "status": status, "demo": True, "created_at": iso()})
            await db.payouts.insert_one({
                "id": gen_id(), "redemption_id": rid, "customer_id": cust["id"], "brand_id": bid,
                "amount_paise": amt_points * 25, "status": status,
                "utr": ("UTR" + gen_id()[:10].upper()) if status == "succeeded" else None,
                "demo": True, "created_at": iso()})
            if status == "failed":
                await db.ledger_entries.insert_one({
                    "id": gen_id(), "customer_id": cust["id"], "brand_id": bid, "type": "redeem_release",
                    "points": amt_points, "ref_type": "redemption", "ref_id": rid,
                    "reason": "Payout failed - points released", "demo": True, "at": iso()})
        # feedback
        if i % 2 == 0:
            await db.feedback_responses.insert_one({
                "id": gen_id(), "customer_id": cust["id"], "brand_id": bid, "rating": random.randint(3, 5),
                "comment": random.choice(["Loved the instant reward!", "Smooth experience", "Payout was quick", ""]),
                "touchpoint": "after_scan", "demo": True, "at": iso()})
        # game plays
        if i % 2 == 1:
            won = random.choice([True, False])
            await db.game_plays.insert_one({
                "id": gen_id(), "customer_id": cust["id"], "brand_id": bid,
                "game_type": random.choice(["scratch", "spin"]), "won": won,
                "prize_points": random.choice([10, 20, 50]) if won else 0, "demo": True, "at": iso()})


async def seed_schemes_games_feedback():
    if not await db.schemes.find_one({}):
        await db.schemes.insert_one({
            "id": gen_id(), "name": "Weekend Glow Bonus", "brand_id": "brownsugar",
            "bonus_type": "additive", "bonus_points": 10, "multiplier": 1.0,
            "conditions": {"days": ["Sat", "Sun"], "categories": ["FACIAL KIT"], "states": []},
            "priority": 10, "enabled": True, "per_customer_cap": 5, "total_budget_points": 50000,
            "used_budget_points": 1240, "demo": True, "created_at": iso()})
        await db.schemes.insert_one({
            "id": gen_id(), "name": "Double Points Launch", "brand_id": "twacha",
            "bonus_type": "multiplier", "bonus_points": 0, "multiplier": 2.0,
            "conditions": {"days": [], "categories": [], "states": ["Maharashtra"]},
            "priority": 20, "enabled": True, "per_customer_cap": 3, "total_budget_points": 30000,
            "used_budget_points": 600, "demo": True, "created_at": iso()})
    if not await db.games.find_one({}):
        await db.games.insert_one({
            "id": gen_id(), "name": "Glow Scratch Card", "game_type": "scratch", "brand_id": "brownsugar",
            "enabled": True, "max_plays_per_customer": 1,
            "slabs": [{"label": "10 Points", "points": 10, "prob": 50},
                      {"label": "20 Points", "points": 20, "prob": 30},
                      {"label": "50 Points", "points": 50, "prob": 10},
                      {"label": "Better luck next time", "points": 0, "prob": 10}],
            "budget_points": 20000, "used_points": 0, "demo": True, "created_at": iso()})
        await db.games.insert_one({
            "id": gen_id(), "name": "Lucky Spin Wheel", "game_type": "spin", "brand_id": "twacha",
            "enabled": True, "max_plays_per_customer": 1,
            "slabs": [{"label": "5 Points", "points": 5, "prob": 40},
                      {"label": "15 Points", "points": 15, "prob": 30},
                      {"label": "30 Points", "points": 30, "prob": 20},
                      {"label": "100 Points", "points": 100, "prob": 5},
                      {"label": "No Win", "points": 0, "prob": 5}],
            "budget_points": 25000, "used_points": 0, "demo": True, "created_at": iso()})
    if not await db.feedback_sets.find_one({}):
        await db.feedback_sets.insert_one({
            "id": gen_id(), "name": "Post-Scan NPS", "brand_id": "ALL", "scale": 5,
            "question": "How happy are you with your reward experience?", "allow_comment": True,
            "trigger": "after_scan", "enabled": True, "created_at": iso()})
    if not await db.settings.find_one({"id": "program"}):
        await db.settings.insert_one({
            "id": "program", "client_label": "SUGAR Cosmetics", "provider": "Powered by TagnPay",
            "points_to_paise": 25, "min_redeem_points": 100, "max_redeem_points": 100000,
            "pooled_redemption": False, "expiry_enabled": False, "daily_redeem_cap_points": 2000,
            "whatsapp_number": "+91 00000 00000", "whatsapp_status": "not_configured",
            "sms_status": "not_configured", "rcs_status": "not_configured",
            "payout_status": "sandbox", "timezone": "Asia/Kolkata", "updated_at": iso()})
    if not await db.campaigns.find_one({}):
        await db.campaigns.insert_one({
            "id": gen_id(), "name": "Festive Glow Blast", "brand_id": "brownsugar", "channel": "whatsapp",
            "status": "draft", "template": "festive_glow", "segment": {"consent": True},
            "audience_count": 0, "demo": True, "created_at": iso()})


async def run_all_seeds():
    await seed_owner()
    await seed_brands()
    if not await db.skus.find_one({}):
        await import_skus()
    await seed_schemes_games_feedback()
    await seed_demo()
