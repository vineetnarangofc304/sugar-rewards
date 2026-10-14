"""Auth routes."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from core import (db, verify_password, create_access_token, get_current_user, clean, iso, now_utc)

router = APIRouter()


class LoginBody(BaseModel):
    email: str
    password: str


@router.post("/login")
async def login(body: LoginBody, request: Request):
    email = body.email.strip().lower()
    ip = request.client.host if request.client else "x"
    ident = f"{ip}:{email}"
    att = await db.login_attempts.find_one({"identifier": ident})
    if att and att.get("count", 0) >= 5 and att.get("locked_until") and att["locked_until"] > now_utc().isoformat():
        raise HTTPException(429, "Too many failed attempts. Please try again later.")
    user = await db.users.find_one({"email": email})
    if not user or not verify_password(body.password, user["password_hash"]):
        await db.login_attempts.update_one({"identifier": ident},
            {"$inc": {"count": 1}, "$set": {"locked_until": (now_utc().replace(microsecond=0)).isoformat()}}, upsert=True)
        raise HTTPException(401, "Invalid email or password")
    await db.login_attempts.delete_one({"identifier": ident})
    token = create_access_token(user["id"], user["email"], user["role"])
    u = clean(dict(user))
    u.pop("password_hash", None)
    return {"access_token": token, "user": u}


@router.get("/me")
async def me(user: dict = Depends(get_current_user)):
    return user
