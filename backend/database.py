"""MongoDB access and index initialization."""
import os
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ASCENDING, DESCENDING, TEXT

from config import MONGO_URI, MONGO_DB


class Database:
    def __init__(self, uri=None):
        self.client = AsyncIOMotorClient(uri or MONGO_URI, serverSelectionTimeoutMS=3000,
                                        connectTimeoutMS=3000, tz_aware=True)
        self.db = self.client[MONGO_DB]

    async def create_indexes(self):
        await self.db.logs.create_index([("service", ASCENDING), ("timestamp", DESCENDING), ("level", ASCENDING)], name="service_timestamp_level_idx")
        await self.db.logs.create_index([("timestamp", DESCENDING)], name="timestamp_desc_idx")
        await self.db.logs.create_index([("level", ASCENDING)], name="level_idx")
        await self.db.logs.create_index([("anomaly_score", DESCENDING)], name="anomaly_score_desc_idx")
        await self.db.logs.create_index([("job_id", ASCENDING)], name="job_id_idx")
        await self.db.logs.create_index([("message", TEXT)], name="text_message_idx")
        await self.db.jobs.create_index([("job_id", ASCENDING)], name="job_id_unique_idx", unique=True)
        await self.db.jobs.create_index([("status", ASCENDING)], name="job_status_idx")
        ttl_days = os.getenv("LOG_TTL_DAYS", "")
        if ttl_days:
            days = int(ttl_days)
            if days <= 0:
                raise ValueError("LOG_TTL_DAYS must be positive")
            await self.db.logs.create_index([("timestamp", ASCENDING)], expireAfterSeconds=86400 * days,
                                            name="ttl_timestamp_idx")

    async def get_db(self):
        return self.db

    async def get_jobs_collection(self):
        return self.db.jobs


db = Database()


async def init_db():
    await db.create_indexes()
