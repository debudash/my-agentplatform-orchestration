"""Routing service: stands in for the external system that holds each Merchant's traffic split. Never imports yuno.

POST /routes/changes applies a Routing Change and requires an Idempotency-Key header. The same key with the same
request returns the original change (200); the same key with a different request is refused (422). A new key
applies the change once (201).
"""

import hashlib
import json
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from decimal import Decimal

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import DateTime, Integer, Numeric, String, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from services.jsonlog import TraceparentMiddleware, caller_context, traceparent_var, tracer

log = logging.getLogger("services.routing")
# S12: a span per applied change, a child of the executor's span, exported only when OTLP is configured.
_tracer = tracer("routing")

DATABASE_URL = os.environ.get("ROUTING_DATABASE_URL", "postgresql+asyncpg://yuno:yuno@postgres:5432/routing")
# The demo's Merchants and Providers (the platform's transaction generator uses the same names): each Merchant
# starts split across three Providers.
PROVIDERS = ["PRV_A", "PRV_B", "PRV_C", "PRV_D"]
MERCHANTS = [f"M-{i:02d}" for i in range(1, 16)]
CODE = r"^[A-Za-z0-9_\-]{1,20}$"


class Base(DeclarativeBase):
    pass


class MerchantRoute(Base):
    __tablename__ = "merchant_routes"
    merchant: Mapped[str] = mapped_column(String(20), primary_key=True)
    provider: Mapped[str] = mapped_column(String(20), primary_key=True)
    pct: Mapped[Decimal] = mapped_column(Numeric(6, 2))


class RouteChange(Base):
    __tablename__ = "route_changes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    merchant: Mapped[str] = mapped_column(String(20))
    from_provider: Mapped[str] = mapped_column(String(20))
    to_provider: Mapped[str] = mapped_column(String(20))
    pct: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    reason: Mapped[str] = mapped_column(String(500), default="")
    # The caller's W3C trace context, so a change can be found in the platform trace of the Run that asked (S12).
    traceparent: Mapped[str | None] = mapped_column(String(55), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    merchant: str = Field(pattern=CODE)
    from_provider: str = Field(pattern=CODE)
    to_provider: str = Field(pattern=CODE)
    pct: float = Field(gt=0, le=100)
    reason: str = Field(default="", max_length=500)


class ChangeOut(BaseModel):
    id: int
    merchant: str
    from_provider: str
    to_provider: str
    pct: float
    reason: str
    idempotency_key: str
    created_at: datetime
    traceparent: str | None = None
    replayed: bool = False


class RouteOut(BaseModel):
    merchant: str
    provider: str
    pct: float


engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
sessions = async_sessionmaker(engine, expire_on_commit=False)


async def _seed() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("ALTER TABLE route_changes ADD COLUMN IF NOT EXISTS traceparent VARCHAR(55)"))
    async with sessions() as s, s.begin():
        if (await s.execute(select(func.count()).select_from(MerchantRoute))).scalar():
            return
        for i, merchant in enumerate(MERCHANTS):
            for k, pct in enumerate((34, 33, 33)):
                s.add(MerchantRoute(merchant=merchant, provider=PROVIDERS[(i + k) % len(PROVIDERS)], pct=pct))


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await _seed()
    yield
    await engine.dispose()


app = FastAPI(title="Routing service", lifespan=lifespan)
app.add_middleware(TraceparentMiddleware)


def _hash(body: ChangeIn) -> str:
    return hashlib.sha256(json.dumps(body.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()


def _out(c: RouteChange, replayed: bool = False) -> ChangeOut:
    return ChangeOut(id=c.id, merchant=c.merchant, from_provider=c.from_provider, to_provider=c.to_provider,
                     pct=float(c.pct), reason=c.reason, idempotency_key=c.idempotency_key, created_at=c.created_at,
                     traceparent=c.traceparent, replayed=replayed)


async def _existing(key: str, request_hash: str) -> JSONResponse | None:
    async with sessions() as s:
        found = (await s.execute(select(RouteChange).where(RouteChange.idempotency_key == key))).scalar_one_or_none()
    if found is None:
        return None
    if found.request_hash != request_hash:
        raise HTTPException(422, "this Idempotency-Key was already used for a different request")
    return JSONResponse(_out(found, replayed=True).model_dump(mode="json"), status_code=200)


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/routes/changes", status_code=201)
async def apply_change(body: ChangeIn, idempotency_key: str = Header(min_length=8, max_length=128)) -> ChangeOut:
    with _tracer.start_as_current_span("routing.apply_change", context=caller_context(),
                                       attributes={"routing.merchant": body.merchant}):
        return await _apply_change(body, idempotency_key)


async def _apply_change(body: ChangeIn, idempotency_key: str) -> ChangeOut:
    request_hash = _hash(body)
    try:
        async with sessions() as s, s.begin():
            # ISS-031: a duplicate arriving while the first request was still in flight missed the key, waited
            # for the split's row lock, then found the split drained and got 422 instead of the original. The
            # key is now locked and looked up inside the transaction, before the split is checked, so the
            # duplicate waits for the first to commit and then replays it.
            await s.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": idempotency_key})
            found = (await s.execute(select(RouteChange).where(RouteChange.idempotency_key == idempotency_key)))\
                .scalar_one_or_none()
            if found is not None:
                if found.request_hash != request_hash:
                    raise HTTPException(422, "this Idempotency-Key was already used for a different request")
                return JSONResponse(_out(found, replayed=True).model_dump(mode="json"), status_code=200)  # type: ignore[return-value]
            rows = {r.provider: r for r in (await s.execute(
                select(MerchantRoute).where(MerchantRoute.merchant == body.merchant).with_for_update())).scalars()}
            source = rows.get(body.from_provider)
            if source is None or float(source.pct) < body.pct:
                raise HTTPException(422, f"{body.merchant} has less than {body.pct:g}% on {body.from_provider}")
            target = rows.get(body.to_provider)
            if target is None:
                target = MerchantRoute(merchant=body.merchant, provider=body.to_provider, pct=0)
                s.add(target)
            pct = Decimal(str(body.pct))
            source.pct -= pct
            target.pct += pct
            change = RouteChange(idempotency_key=idempotency_key, request_hash=request_hash, merchant=body.merchant,
                                 from_provider=body.from_provider, to_provider=body.to_provider, pct=pct,
                                 reason=body.reason, traceparent=traceparent_var.get())
            s.add(change)
            await s.flush()
            await s.refresh(change)
            log.info("routing change applied", extra={"fields": {"change_id": change.id, "merchant": body.merchant,
                                                                 "traceparent": change.traceparent}})
            return _out(change)
    except IntegrityError:  # the same key arrived concurrently and the other request won
        replay = await _existing(idempotency_key, request_hash)
        if replay is None:
            raise
        return replay  # type: ignore[return-value]


@app.get("/routes/changes")
async def list_changes(idempotency_key: str | None = None, merchant: str | None = None,
                       limit: int = Query(100, le=500)) -> list[ChangeOut]:
    q = select(RouteChange).order_by(RouteChange.id.desc()).limit(limit)
    if idempotency_key:
        q = q.where(RouteChange.idempotency_key == idempotency_key)
    if merchant:
        q = q.where(RouteChange.merchant == merchant)
    async with sessions() as s:
        return [_out(c) for c in (await s.execute(q)).scalars()]


@app.get("/routes/{merchant}")
async def get_routes(merchant: str) -> list[RouteOut]:
    async with sessions() as s:
        rows = (await s.execute(select(MerchantRoute).where(MerchantRoute.merchant == merchant)
                                .order_by(MerchantRoute.provider))).scalars().all()
    if not rows:
        raise HTTPException(404, "unknown Merchant")
    return [RouteOut(merchant=r.merchant, provider=r.provider, pct=float(r.pct)) for r in rows]
