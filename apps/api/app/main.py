import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api import public
from app.api.v1.router import build_v1_router
from app.api.webhooks import missed_call, razorpay, telephony, voice, whatsapp
from app.core.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.core.http_security import (
    BodyLimitMiddleware,
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
    default_rules,
)
from app.core.logging import configure_logging, request_id_var
from app.core.monitoring import init_monitoring
from app.core.prodcheck import check_production
from app.db.session import get_engine
from app.integrations.llm.status import log_ai_status
from app.workers.messaging import run_forever

logger = logging.getLogger("app.request")


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    if settings.is_production:
        report = check_production(settings)
        for warning in report.warnings:
            logger.warning("production_config_warning", extra={"detail": warning})
        if not report.ok:
            for problem in report.errors:
                logger.critical("production_config_error", extra={"detail": problem})
            raise RuntimeError(
                "Refusing to start: unsafe production configuration:\n- "
                + "\n- ".join(report.errors)
            )
    init_monitoring(settings)
    log_ai_status(
        settings, logger
    )  # says clearly if the assistant cannot reply; never prints the key
    stop = asyncio.Event()
    worker: asyncio.Task[None] | None = None
    if settings.messaging_dispatcher_enabled and (
        (
            settings.messaging_provider == "whatsapp_cloud"
            and settings.whatsapp_access_token is not None
        )
        or settings.exotel_reconcile_calls
    ):
        worker = asyncio.create_task(run_forever(settings, stop=stop), name="messaging-worker")
    yield
    stop.set()
    if worker is not None:
        worker.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await worker
    await get_engine().dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, json_logs=settings.is_production)

    app = FastAPI(
        title="MissedCall AI API",
        version="0.1.0",
        lifespan=_lifespan,
        # No interactive docs in production.
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/openapi.json",
    )

    # Middleware order: the LAST one added is the OUTERMOST. Limits sit inside CORS so that even a 413 or
    # 429 carries CORS headers (the browser could not read it otherwise); security headers wrap everything.
    app.add_middleware(BodyLimitMiddleware, max_bytes=settings.max_request_body_bytes)
    if settings.rate_limit_enabled:
        app.add_middleware(
            RateLimitMiddleware,
            rules=default_rules(
                settings.rate_limit_general_per_minute,
                settings.rate_limit_sensitive_per_minute,
                settings.rate_limit_webhook_per_minute,
            ),
            trusted_hops=settings.trusted_proxy_hops,
        )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,  # bearer tokens, not cookies
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Business-Id", "X-Request-Id"],
        expose_headers=["X-Request-Id", "Retry-After"],
    )
    app.add_middleware(SecurityHeadersMiddleware, production=settings.is_production)

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Never trust a client-supplied id verbatim: keep it only if it looks like a short token.
        incoming = request.headers.get("x-request-id", "")
        rid = (
            incoming
            if incoming.isascii() and incoming.replace("-", "").isalnum() and len(incoming) <= 64
            else uuid.uuid4().hex
        )
        token = request_id_var.set(rid)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["X-Request-Id"] = rid
        logger.info(
            "request",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                "request_id": rid,
            },
        )
        return response

    register_error_handlers(app)

    @app.get("/healthz", tags=["health"])
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz", tags=["health"])
    async def readyz() -> Response:
        try:
            async with get_engine().connect() as conn:
                await conn.execute(text("select 1"))
        except Exception:
            logger.exception("readiness_check_failed")
            return Response(
                '{"status":"unavailable"}', status_code=503, media_type="application/json"
            )
        return Response('{"status":"ready"}', media_type="application/json")

    app.include_router(build_v1_router(settings), prefix="/api/v1")
    # Provider-facing, unauthenticated-by-JWT (signature-verified) routes live under /api/webhooks.
    app.include_router(missed_call.router, prefix="/api")
    app.include_router(whatsapp.router, prefix="/api")
    app.include_router(telephony.router, prefix="/api")
    app.include_router(voice.router, prefix="/api")
    app.include_router(razorpay.router, prefix="/api")
    app.include_router(public.router, prefix="/api")  # unauthenticated, read-only (plan catalogue)
    return app


app = create_app()
