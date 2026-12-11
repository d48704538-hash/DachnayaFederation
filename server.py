
import os
import json
import hmac
import hashlib
import time
from urllib.parse import parse_qsl
from pathlib import Path

import asyncpg
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

BOT_TOKEN = os.environ["BOT_TOKEN"]
DATABASE_URL = os.environ["DATABASE_URL"]
PRESIDENT_ID = int(os.environ["PRESIDENT_ID"])

app = FastAPI(title="Дачная Федерация")

STATUSES = {
    "active": "Активный",
    "suspended": "Приостановлен",
    "revoked": "Лишён гражданства"
}


async def get_db():
    return await asyncpg.connect(DATABASE_URL)


@app.on_event("startup")
async def startup():
    db = await get_db()
    try:
        await db.execute("""
            CREATE SEQUENCE IF NOT EXISTS passport_seq START 1
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS citizens (
                telegram_id BIGINT PRIMARY KEY,
                passport TEXT UNIQUE NOT NULL,
                first_name TEXT NOT NULL,
                last_name TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                registered TIMESTAMPTZ DEFAULT NOW()
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS presidential_log (
                id BIGSERIAL PRIMARY KEY,
                citizen_id BIGINT NOT NULL,
                old_status TEXT,
                new_status TEXT NOT NULL,
                president_id BIGINT NOT NULL,
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)
    finally:
        await db.close()


def verify_telegram(init_data: str) -> int:
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = pairs.pop("hash")
        pairs.pop("signature", None)

        auth_date = int(pairs["auth_date"])

        if time.time() - auth_date > 3600:
            raise ValueError("Авторизация устарела")

        data_check = "\n".join(
            f"{key}={value}"
            for key, value in sorted(pairs.items())
        )

        secret = hmac.new(
            b"WebAppData",
            BOT_TOKEN.encode(),
            hashlib.sha256
        ).digest()

        calculated = hmac.new(
            secret,
            data_check.encode(),
            hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(calculated, received_hash):
            raise ValueError("Неверная подпись")

        user = json.loads(pairs["user"])
        return int(user["id"])

    except Exception:
        raise HTTPException(
            status_code=401,
            detail="Не удалось проверить Telegram"
        )


def get_user(init_data: str) -> int:
    return verify_telegram(init_data)


def require_president(init_data: str) -> int:
    user_id = get_user(init_data)

    if user_id != PRESIDENT_ID:
        raise HTTPException(
            status_code=403,
            detail="Доступ разрешён только президенту"
        )

    return user_id


@app.get("/")
async def home():
    return FileResponse("index.html")


@app.get("/gerb.png")
async def emblem():
    return FileResponse("gerb.png")


@app.get("/api/me")
async def me(
    x_telegram_init_data: str = Header()
):
    user_id = get_user(x_telegram_init_data)

    return {
        "telegram_id": user_id,
        "is_president": user_id == PRESIDENT_ID
    }


@app.get("/api/passport")
async def my_passport(
    x_telegram_init_data: str = Header()
):
    user_id = get_user(x_telegram_init_data)

    db = await get_db()
    try:
        citizen = await db.fetchrow("""
            SELECT passport, first_name, last_name,
                   status, registered
            FROM citizens
            WHERE telegram_id=$1
        """, user_id)

        if not citizen:
            raise HTTPException(
                status_code=404,
                detail="Вы ещё не зарегистрированы"
            )

        result = dict(citizen)
        result["registered"] = result["registered"].isoformat()
        return result

    finally:
        await db.close()

@app.get("/api/citizens")
async def citizens(
    x_telegram_init_data: str = Header()
):
    require_president(x_telegram_init_data)

    db = await get_db()
    try:
        rows = await db.fetch("""
            SELECT telegram_id, passport, first_name,
                   last_name, status, registered
            FROM citizens
            ORDER BY registered DESC
        """)

        result = [
            {
                **dict(row),
                "registered": row["registered"].isoformat()
            }
            for row in rows
        ]

        return {
            "total": len(result),
            "active": sum(
                c["status"] == "active" for c in result
            ),
            "citizens": result
        }
    finally:
        await db.close()


class StatusRequest(BaseModel):
    status: str


@app.patch("/api/citizens/{citizen_id}/status")
async def change_status(
    citizen_id: int,
    body: StatusRequest,
    x_telegram_init_data: str = Header()
):
    president = require_president(x_telegram_init_data)

    if body.status not in STATUSES:
        raise HTTPException(
            status_code=400,
            detail="Недопустимый статус"
        )

    db = await get_db()
    try:
        async with db.transaction():
            citizen = await db.fetchrow("""
                SELECT status FROM citizens
                WHERE telegram_id=$1
                FOR UPDATE
            """, citizen_id)

            if not citizen:
                raise HTTPException(
                    status_code=404,
                    detail="Гражданин не найден"
                )

            old_status = citizen["status"]

            if old_status == body.status:
                return {"success": True, "message": "Статус не изменился"}

            await db.execute("""
                UPDATE citizens
                SET status=$1
                WHERE telegram_id=$2
            """, body.status, citizen_id)

            await db.execute("""
                INSERT INTO presidential_log
                (citizen_id, old_status, new_status, president_id)
                VALUES ($1, $2, $3, $4)
            """, citizen_id, old_status, body.status, president)

        return {
            "success": True,
            "old_status": old_status,
            "new_status": body.status
        }
    finally:
        await db.close()


@app.get("/api/log")
async def presidential_log(
    x_telegram_init_data: str = Header()
):
    require_president(x_telegram_init_data)

    db = await get_db()
    try:
        rows = await db.fetch("""
            SELECT * FROM presidential_log
            ORDER BY id DESC LIMIT 100
        """)

        return {
            "logs": [
                {
                    **dict(row),
                    "created_at": row["created_at"].isoformat()
                }
                for row in rows
            ]
        }
    finally:
        await db.close()
