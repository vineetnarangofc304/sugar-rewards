from dotenv import load_dotenv
from pathlib import Path
load_dotenv(Path(__file__).parent / ".env")

import os
import logging
from fastapi import FastAPI, APIRouter
from starlette.middleware.cors import CORSMiddleware

from core import db
import seed as seedmod
import routes_auth, routes_catalog, routes_loyalty, routes_ops, routes_wa

app = FastAPI(title="Sugar Cosmetics Group Rewards API", description="Powered by TagnPay")

api_router = APIRouter(prefix="/api")


@api_router.get("/")
async def root():
    return {"message": "Sugar Cosmetics Group Rewards API", "provider": "Powered by TagnPay"}


api_router.include_router(routes_auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(routes_catalog.router, tags=["catalog"])
api_router.include_router(routes_loyalty.router, tags=["loyalty"])
api_router.include_router(routes_ops.router, tags=["ops"])
api_router.include_router(routes_wa.router, tags=["whatsapp"])

app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)


@app.on_event("startup")
async def startup():
    await db.users.create_index("email", unique=True)
    await db.customers.create_index("phone")
    await db.qr_tokens.create_index("token", unique=True)
    await db.skus.create_index("stable_key", unique=True)
    try:
        await db.skus.create_index([("brand_id", 1), ("display_code", 1)], unique=True,
                                   partialFilterExpression={"code_status": "manual"})
    except Exception as e:
        logging.getLogger(__name__).warning(f"SKU code index not created: {e}")
    await db.ledger_entries.create_index("customer_id")
    await db.payouts.create_index("idempotency_key")
    await db.wa_messages.create_index([("phone", 1), ("at", 1)])
    await db.wa_messages.create_index("mid")
    await db.wa_sessions.create_index("phone", unique=True)
    await db.reward_orders.create_index("created_at")
    await seedmod.run_all_seeds()
    logger.info("Startup seed complete")


@app.on_event("shutdown")
async def shutdown():
    from core import client
    client.close()
