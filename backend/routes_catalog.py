"""Brands, SKU master, workbook import, categories review."""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Optional
from core import (db, get_current_user, require_roles, scope_filter, user_brand_ids,
                  clean, gen_id, iso, audit, ALL_BRANDS)
from pymongo.errors import DuplicateKeyError
import report_logic as RL
import seed as seedmod

router = APIRouter()


@router.get("/brands")
async def list_brands(user: dict = Depends(get_current_user)):
    allowed = user_brand_ids(user)
    q = {} if allowed is None else {"id": {"$in": allowed}}
    brands = await db.brands.find(q).to_list(50)
    return [clean(b) for b in brands]


class BrandUpdate(BaseModel):
    name: Optional[str] = None
    accent: Optional[str] = None
    welcome: Optional[str] = None
    active: Optional[bool] = None
    default_reward_points: Optional[int] = None


@router.patch("/brands/{brand_id}")
async def update_brand(brand_id: str, body: BrandUpdate,
                       user: dict = Depends(require_roles("super_admin", "group_admin", "brand_manager"))):
    allowed = user_brand_ids(user)
    if allowed is not None and brand_id not in allowed:
        raise HTTPException(403, "Not authorized for this brand")
    upd = {k: v for k, v in body.model_dump().items() if v is not None}
    upd["updated_at"] = iso()
    await db.brands.update_one({"id": brand_id}, {"$set": upd})
    await audit(user, "brand.update", "brand", brand_id, upd)
    return clean(await db.brands.find_one({"id": brand_id}))


@router.get("/skus")
async def list_skus(user: dict = Depends(get_current_user),
                    brand: Optional[str] = None, category: Optional[str] = None,
                    status: Optional[str] = None, search: Optional[str] = None,
                    page: int = 1, page_size: int = 25):
    f = scope_filter(user, brand)
    if category:
        f["category"] = category
    if status:
        f["status"] = status
    if search:
        f["$or"] = [{"name": {"$regex": search, "$options": "i"}},
                    {"display_code": {"$regex": search, "$options": "i"}}]
    total = await db.skus.count_documents(f)
    items = await db.skus.find(f).sort("sheet", 1).skip((page - 1) * page_size).limit(page_size).to_list(page_size)
    return {"total": total, "page": page, "page_size": page_size, "items": [clean(s) for s in items]}


@router.get("/skus/facets")
async def sku_facets(user: dict = Depends(get_current_user)):
    f = scope_filter(user, None)
    cats = await db.skus.distinct("category", f)
    return {"categories": sorted([c for c in cats if c])}


class SkuUpdate(BaseModel):
    reward_points: Optional[int] = None
    category: Optional[str] = None
    approve_code: Optional[bool] = None
    status: Optional[str] = None


@router.patch("/skus/{sku_id}")
async def update_sku(sku_id: str, body: SkuUpdate,
                     user: dict = Depends(require_roles("super_admin", "group_admin", "brand_manager", "operations"))):
    sku = await db.skus.find_one({"id": sku_id})
    if not sku:
        raise HTTPException(404, "SKU not found")
    allowed = user_brand_ids(user)
    if allowed is not None and sku["brand_id"] not in allowed:
        raise HTTPException(403, "Not authorized for this brand")
    upd = {}
    if body.reward_points is not None:
        if body.reward_points < 0:
            raise HTTPException(400, "Reward points cannot be negative")
        upd["reward_points"] = body.reward_points
    if body.category is not None:
        upd["category"] = body.category.strip()
        upd["category_needs_review"] = False
    if body.approve_code:
        if sku.get("code_status") == "proposed_awaiting_approval":
            upd["code_status"] = "approved"
    if body.status:
        if body.status == "active":
            rp = upd.get("reward_points", sku.get("reward_points"))
            if not rp or rp <= 0:
                raise HTTPException(400, "Set an approved reward value (greater than zero) before activating this SKU")
        upd["status"] = body.status
    upd["updated_at"] = iso()
    await db.skus.update_one({"id": sku_id}, {"$set": upd})
    await audit(user, "sku.update", "sku", sku_id, upd)
    return clean(await db.skus.find_one({"id": sku_id}))


@router.post("/skus")
async def create_sku(body: dict,
                     user: dict = Depends(require_roles("super_admin", "group_admin", "brand_manager", "operations"))):
    """Add a SKU with strict type validation, per-brand dedupe (name + code) and brand permissions."""
    for k in ("brand_id", "name", "category", "display_code"):
        if body.get(k) is not None and not isinstance(body[k], str):
            raise HTTPException(400, f"{k} must be text")
    brand_ids = await db.brands.distinct("id")
    allowed = user_brand_ids(user)
    existing = await db.skus.find({"brand_id": body.get("brand_id")},
                                  {"stable_key": 1, "name": 1, "display_code": 1}).to_list(None)
    try:
        doc = RL.build_new_sku(body, brand_ids, allowed, existing)
    except RL.SkuValidationError as e:
        raise HTTPException(e.status, e.message)
    doc["id"] = gen_id()
    doc["created_at"] = iso()
    doc["updated_at"] = iso()
    try:
        await db.skus.insert_one(doc)
    except DuplicateKeyError:
        raise HTTPException(409, f"A SKU named '{doc['name']}' already exists for this brand")
    await audit(user, "sku.create", "sku", doc["id"], {"brand_id": doc["brand_id"], "name": doc["name"]})
    return clean(await db.skus.find_one({"id": doc["id"]}))


@router.get("/import-batches")
async def import_batches(user: dict = Depends(get_current_user)):
    rows = await db.import_batches.find({}).sort("at", -1).to_list(50)
    return [clean(r) for r in rows]


@router.post("/import/reimport")
async def reimport(user: dict = Depends(require_roles("super_admin", "group_admin", "operations"))):
    res = await seedmod.import_skus()
    await audit(user, "import.reimport", "import_batch", "", res)
    return {"ok": True, **res, "message": "Re-import idempotent: existing SKUs matched by stable key, no duplicates created."}


@router.get("/categories/review")
async def categories_review(user: dict = Depends(get_current_user)):
    f = scope_filter(user, None)
    blanks = await db.skus.find({**f, "category_needs_review": True}).to_list(100)
    variants = {
        "mani_pedi": ["MANI PEDI KIT", "MENI PEDI KIT", "MANI-PEDI"],
        "cram_pack": ["CRAM , PACK, GEL ,SCRUB", "CRAM , PACK ,GEL ,SCRUB"],
        "sog_generic": ["SOG"],
    }
    return {"blank": [clean(s) for s in blanks], "variant_groups": variants}


@router.get("/setup-summary")
async def setup_summary(user: dict = Depends(get_current_user)):
    f = scope_filter(user, None)
    total = await db.skus.count_documents(f)
    pending_points = await db.skus.count_documents({**f, "reward_points": None})
    missing_codes = await db.skus.count_documents({**f, "code_status": "proposed_awaiting_approval"})
    cat_review = await db.skus.count_documents({**f, "category_needs_review": True})
    brands = await db.brands.count_documents({} if user_brand_ids(user) is None else {"id": {"$in": user_brand_ids(user)}})
    return {"brands": brands, "skus": total, "reward_values_pending": pending_points,
            "source_codes_missing": missing_codes, "categories_needing_review": cat_review}
