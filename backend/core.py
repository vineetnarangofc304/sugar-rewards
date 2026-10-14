"""Shared core: env, db, models, auth, helpers for Sugar Cosmetics Group Rewards."""
import os
import jwt
import bcrypt
import uuid
import secrets
from pathlib import Path
from dotenv import load_dotenv
from datetime import datetime, timezone, timedelta
from typing import Optional, Annotated, Any
from fastapi import Request, HTTPException, Depends
from pydantic import BaseModel, Field, BeforeValidator, ConfigDict
from motor.motor_asyncio import AsyncIOMotorClient

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

mongo_url = os.environ["MONGO_URL"]
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ["DB_NAME"]]

JWT_ALGORITHM = "HS256"
IST = timezone(timedelta(hours=5, minutes=30))

ALL_BRANDS = "ALL"

# Role -> capabilities
ROLES = {
    "super_admin": "TagnPay Super Admin",
    "group_admin": "Client Group Admin",
    "brand_manager": "Brand Manager",
    "operations": "Operations",
    "finance": "Finance",
    "analyst": "Analyst",
    "support": "Support",
}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: Optional[datetime] = None) -> str:
    return (dt or now_utc()).isoformat()


def gen_id() -> str:
    return str(uuid.uuid4())


PyObjectId = Annotated[str, BeforeValidator(str)]


def get_jwt_secret() -> str:
    return os.environ["JWT_SECRET"]


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def create_access_token(user_id: str, email: str, role: str) -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "role": role,
        "exp": now_utc() + timedelta(days=7),
        "type": "access",
    }
    return jwt.encode(payload, get_jwt_secret(), algorithm=JWT_ALGORITHM)


async def get_current_user(request: Request) -> dict:
    token = None
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:]
    if not token:
        token = request.cookies.get("access_token")
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = jwt.decode(token, get_jwt_secret(), algorithms=[JWT_ALGORITHM])
        user = await db.users.find_one({"id": payload["sub"]})
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        user.pop("_id", None)
        user.pop("password_hash", None)
        return user
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")


def require_roles(*allowed: str):
    async def dep(user: dict = Depends(get_current_user)) -> dict:
        if user.get("role") not in allowed:
            raise HTTPException(status_code=403, detail="Insufficient permissions for this action")
        return user
    return dep


def user_brand_ids(user: dict) -> Optional[list]:
    """Return list of brand ids the user may access, or None for all brands."""
    if user.get("role") in ("super_admin", "group_admin", "finance", "analyst", "operations", "support"):
        return None
    return user.get("brand_access") or []


def scope_filter(user: dict, selected_brand: Optional[str]) -> dict:
    """Build a brand_id mongo filter honoring both user permissions and the selected brand."""
    allowed = user_brand_ids(user)
    f: dict = {}
    if selected_brand and selected_brand != ALL_BRANDS:
        if allowed is not None and selected_brand not in allowed:
            raise HTTPException(status_code=403, detail="You are not authorized for this brand")
        f["brand_id"] = selected_brand
    elif allowed is not None:
        f["brand_id"] = {"$in": allowed}
    return f


async def audit(user: dict, action: str, entity: str, entity_id: str = "", meta: dict = None):
    await db.audit_events.insert_one({
        "id": gen_id(),
        "actor_id": user.get("id"),
        "actor_email": user.get("email"),
        "action": action,
        "entity": entity,
        "entity_id": entity_id,
        "meta": meta or {},
        "at": iso(),
    })


def clean(doc: dict) -> dict:
    if doc:
        doc.pop("_id", None)
    return doc
