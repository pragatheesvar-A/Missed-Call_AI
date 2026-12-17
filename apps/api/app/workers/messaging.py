"""Background delivery worker: sends queued WhatsApp messages and recovers interrupted work.

Runs inside the API process by default (see ``messaging_dispatcher_enabled``); to run it on its own:

    python -m app.workers.messaging

Any number of workers may run at once: messages are claimed with FOR UPDATE SKIP LOCKED.
"""

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import get_sessionmaker
from app.integrations.calendar.factory import default_calendar_factory
from app.integrations.llm.factory import get_llm_client
from app.integrations.messaging.factory import build_provider
from app.integrations.telephony.exotel import ExotelProvider
from app.services.messaging.dispatcher import dispatch_due
from app.services.messaging.whatsapp_inbound import recover
from app.services.telephony.reconcile import reconcile_calls

logger = logging.getLogger(__name__)
RECOVER_EVERY_TICKS = 15


async def run_forever(
    settings: Settings,
    maker: async_sessionmaker[AsyncSession] | None = None,
    stop: asyncio.Event | None = None,
) -> None:
    maker = maker or get_sessionmaker()
    stop = stop or asyncio.Event()
    tick = 0
    logger.info("messaging_worker_started", extra={"provider": settings.messaging_provider})
    while not stop.is_set():
        tick += 1
        try:
            if settings.messaging_provider == "whatsapp_cloud":
                await dispatch_due(maker, build_provider(settings), settings)
                if tick % RECOVER_EVERY_TICKS == 0:
                    await recover(maker, settings, get_llm_client, default_calendar_factory)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("messaging_worker_tick_failed")
        try:
            if settings.exotel_reconcile_calls and tick % RECOVER_EVERY_TICKS == 0:
                await reconcile_calls(maker, settings, ExotelProvider(settings))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("call_reconcile_tick_failed")
        try:
            await asyncio.wait_for(
                stop.wait(), timeout=settings.messaging_dispatch_interval_seconds
            )
        except TimeoutError:
            pass
    logger.info("messaging_worker_stopped")


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json_logs=settings.is_production)
    if settings.messaging_provider == "simulated":
        logger.warning("messaging_worker_idle: MESSAGING_PROVIDER=simulated has nothing to deliver")
    try:
        asyncio.run(run_forever(settings))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
