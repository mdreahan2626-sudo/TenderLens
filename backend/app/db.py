from __future__ import annotations

from typing import Optional

from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase

from app.config import get_settings


class MongoDB:
    client: Optional[AsyncIOMotorClient] = None
    db: Optional[AsyncIOMotorDatabase] = None


mongo = MongoDB()


async def connect_to_mongo() -> None:
    settings = get_settings()
    mongo.client = AsyncIOMotorClient(settings.mongodb_uri)
    mongo.db = mongo.client[settings.mongodb_db]

    # Create useful indexes for fast filtering and deadline alerts
    await mongo.db["tenders"].create_index("tender_id", unique=True)
    await mongo.db["tenders"].create_index("closing_date")
    await mongo.db["tenders"].create_index("state")
    await mongo.db["chunks"].create_index([("tender_id", 1), ("page_number", 1)])
    await mongo.db["alerts"].create_index("tender_id")


async def close_mongo_connection() -> None:
    if mongo.client is not None:
        mongo.client.close()
        mongo.client = None
        mongo.db = None


def get_db() -> AsyncIOMotorDatabase:
    if mongo.db is None:
        raise RuntimeError("MongoDB is not connected")
    return mongo.db
