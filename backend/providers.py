"""External providers: Karix (WhatsApp send) and RazorpayX (UPI validation + payouts)."""
import os
import hmac
import hashlib
import asyncio
import httpx

KARIX_URL = "https://rcmapi.instaalerts.zone/services/rcm/sendMessage"
RZP_URL = "https://api.razorpay.com/v1"


class ProviderError(Exception):
    def __init__(self, msg, status=None):
        super().__init__(msg)
        self.status = status


def karix_configured() -> bool:
    return bool(os.environ.get("KARIX_API_KEY"))


def rzp_configured() -> bool:
    return all(os.environ.get(k) for k in ("RAZORPAYX_KEY_ID", "RAZORPAYX_KEY_SECRET", "RAZORPAYX_ACCOUNT_NUMBER"))


def rzp_test_mode() -> bool:
    return os.environ.get("RAZORPAYX_KEY_ID", "").startswith("rzp_test_")


def karix_content(msg: dict) -> dict:
    body = msg["text"][:1024]
    if msg.get("cta"):
        return {"type": "INTERACTIVE", "interactive": {
            "type": "cta_url", "body": {"text": body},
            "action": {"name": "cta_url", "parameters": {"display_text": msg["cta"]["label"][:20], "url": msg["cta"]["url"]}}}}
    if msg.get("list"):
        lst = msg["list"]
        return {"type": "INTERACTIVE", "interactive": {
            "type": "list", "body": {"text": body},
            "action": {"button": lst["button"][:20], "sections": [{"title": lst.get("title", "Options")[:24], "rows": [
                {"id": r["id"], "title": r["title"][:24], **({"description": r["description"][:72]} if r.get("description") else {})}
                for r in lst["rows"][:10]]}]}}}
    if msg.get("buttons"):
        return {"type": "INTERACTIVE", "interactive": {
            "type": "button", "body": {"text": body},
            "action": {"buttons": [{"type": "reply", "reply": {"id": b["id"], "title": b["title"][:20]}} for b in msg["buttons"][:3]]}}}
    return {"type": "TEXT", "text": msg["text"][:4096], "preview_url": True}


async def karix_send(to_digits: str, sender_digits: str, msg: dict, cust_ref: str) -> dict:
    content = karix_content(msg)
    content.setdefault("preview_url", False)
    content["shorten_url"] = False
    payload = {"message": {"channel": "WABA", "content": content,
                           "recipient": {"to": to_digits, "recipient_type": "individual", "reference": {"cust_ref": cust_ref}},
                           "sender": {"from": sender_digits}},
               "metaData": {"version": "v1.0.9"}}
    if os.environ.get("KARIX_WEBHOOK_DN_ID"):
        payload["message"]["preferences"] = {"webHookDNId": os.environ["KARIX_WEBHOOK_DN_ID"]}
    headers = {"Authentication": f"Bearer {os.environ['KARIX_API_KEY']}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post(KARIX_URL, json=payload, headers=headers)
    try:
        data = r.json()
    except Exception:
        data = {"raw": r.text[:300]}
    ok = r.status_code == 200 and str(data.get("statusCode", "200")) in ("200", "202")
    return {"ok": ok, "mid": data.get("mid"), "error": None if ok else f"HTTP {r.status_code}: {str(data)[:300]}"}


def _rzp_auth():
    return (os.environ["RAZORPAYX_KEY_ID"], os.environ["RAZORPAYX_KEY_SECRET"])


def _contact(name, phone, ref):
    return {"name": (name or "Beauty Club Member")[:50], "contact": phone[-10:], "type": "customer", "reference_id": ref[:40]}


async def rzp_validate_vpa(vpa: str, name: str, phone: str, ref: str) -> dict:
    body = {"account_number": os.environ["RAZORPAYX_ACCOUNT_NUMBER"],
            "fund_account": {"account_type": "vpa", "vpa": {"address": vpa}, "contact": _contact(name, phone, ref)}}
    async with httpx.AsyncClient(timeout=20, auth=_rzp_auth()) as c:
        r = await c.post(f"{RZP_URL}/fund_accounts/validations", json=body)
        if r.status_code >= 500 or r.status_code in (401, 403):
            raise ProviderError(f"RazorpayX validation HTTP {r.status_code}")
        if r.status_code >= 400:
            return {"valid": False, "name": None}
        v = r.json()
        for _ in range(8):
            if v.get("status") == "completed":
                break
            await asyncio.sleep(1.5)
            v = (await c.get(f"{RZP_URL}/fund_accounts/validations/{v['id']}")).json()
    if v.get("status") != "completed":
        raise ProviderError("RazorpayX validation timed out")
    res = v.get("results") or {}
    return {"valid": res.get("account_status") == "active", "name": res.get("registered_name")}


async def rzp_create_payout(amount_paise: int, vpa: str, name: str, phone: str, customer_id: str, ref: str) -> dict:
    body = {"account_number": os.environ["RAZORPAYX_ACCOUNT_NUMBER"], "amount": amount_paise, "currency": "INR",
            "mode": "UPI", "purpose": "cashback", "queue_if_low_balance": True, "reference_id": ref[:40],
            "narration": "Beauty Club Reward",
            "fund_account": {"account_type": "vpa", "vpa": {"address": vpa}, "contact": _contact(name, phone, customer_id)}}
    async with httpx.AsyncClient(timeout=30, auth=_rzp_auth()) as c:
        r = await c.post(f"{RZP_URL}/payouts", json=body, headers={"X-Payout-Idempotency": ref})
    if r.status_code >= 400:
        raise ProviderError(f"RazorpayX payout HTTP {r.status_code}: {r.text[:300]}", r.status_code)
    return r.json()


async def rzp_find_payout_by_ref(ref: str):
    async with httpx.AsyncClient(timeout=20, auth=_rzp_auth()) as c:
        r = await c.get(f"{RZP_URL}/payouts", params={"account_number": os.environ["RAZORPAYX_ACCOUNT_NUMBER"], "reference_id": ref[:40]})
    if r.status_code >= 400:
        raise ProviderError(f"RazorpayX payout search HTTP {r.status_code}", r.status_code)
    items = r.json().get("items") or []
    return items[0] if items else None


async def rzp_get_payout(payout_id: str) -> dict:
    async with httpx.AsyncClient(timeout=20, auth=_rzp_auth()) as c:
        r = await c.get(f"{RZP_URL}/payouts/{payout_id}")
    if r.status_code >= 400:
        raise ProviderError(f"RazorpayX payout lookup HTTP {r.status_code}")
    return r.json()


def rzp_verify_signature(raw: bytes, signature: str) -> bool:
    secret = os.environ.get("RAZORPAYX_WEBHOOK_SECRET")
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)
