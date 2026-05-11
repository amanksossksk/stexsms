"""Application entrypoint: ``python -m strex_bot`` or the ``strex-bot`` console script."""

from __future__ import annotations

import asyncio
import logging
import signal
import sys

import httpx

from strex_bot.bot import build_bot, build_dispatcher, send_otp_notification
from strex_bot.config import load_settings
from strex_bot.crypto import CredentialCipher
from strex_bot.db import Database, IssuedNumber
from strex_bot.services.account_manager import AccountManager
from strex_bot.services.keep_alive import KeepAliveServer
from strex_bot.services.poller import OtpPoller
from strex_bot.services.range_alerter import RangeAlerter
from strex_bot.services.token_refresher import TokenRefresher

logger = logging.getLogger("strex_bot")


def _setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    # Quiet down noisy libs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)


async def _amain() -> None:
    settings = load_settings()
    _setup_logging(settings.log_level)

    db = Database(settings.database_path)
    await db.connect()

    cipher = CredentialCipher(settings.fernet_key)
    http_client = httpx.AsyncClient(timeout=20.0, follow_redirects=False)
    account_manager = AccountManager(
        db=db, cipher=cipher, settings=settings, http_client=http_client
    )

    bot = build_bot(settings)
    dp = build_dispatcher(settings=settings, db=db, account_manager=account_manager)

    async def on_otp(tg_user_id: int, issued: IssuedNumber, code: str | None, message: str) -> None:
        await send_otp_notification(bot, tg_user_id, issued, code, message)

    refresher = TokenRefresher(account_manager=account_manager)
    refresher.start()

    poller: OtpPoller | None = None
    if settings.auto_poll_otps:
        poller = OtpPoller(db=db, account_manager=account_manager, settings=settings, on_otp=on_otp)
        poller.start()
        logger.info("AUTO_POLL_OTPS=true → background OTP poller running")
    else:
        logger.info("AUTO_POLL_OTPS=false → OTP polling is on-demand via 🔄 Check OTP button")

    range_alerter: RangeAlerter | None = None
    if settings.range_alerter_enabled:

        async def _send_to_chat(chat_id: int, html: str) -> None:
            try:
                await bot.send_message(chat_id, html, parse_mode="HTML")
            except Exception:
                logger.exception("RangeAlerter: send_message failed for chat=%d", chat_id)

        range_alerter = RangeAlerter(
            settings=settings,
            http_client=http_client,
            send=_send_to_chat,
        )
        range_alerter.start()
        logger.info(
            "RANGE_ALERTER_ENABLED=true → range alerter polling for chat %d",
            settings.range_alerter_chat_id,
        )
    else:
        logger.info("RANGE_ALERTER_ENABLED=false → range alerter disabled")

    keep_alive: KeepAliveServer | None = None
    if settings.keep_alive_enabled:
        keep_alive = KeepAliveServer(
            host=settings.keep_alive_host,
            port=settings.keep_alive_port,
        )
        await keep_alive.start()
        logger.info(
            "KEEP_ALIVE_ENABLED=true → HTTP server on %s:%d (point UptimeRobot here)",
            settings.keep_alive_host,
            settings.keep_alive_port,
        )
    else:
        logger.info("KEEP_ALIVE_ENABLED=false → no HTTP keep-alive server")

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    def _signal_stop() -> None:
        logger.info("Shutdown signal received")
        stop.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _signal_stop)
        except NotImplementedError:
            # Windows: signals can't be added to event loop.
            pass

    polling_task = asyncio.create_task(
        dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types()),
        name="aiogram-polling",
    )

    try:
        await stop.wait()
    finally:
        logger.info("Shutting down…")
        await dp.stop_polling()
        polling_task.cancel()
        try:
            await polling_task
        except (asyncio.CancelledError, Exception):
            pass
        if poller is not None:
            await poller.stop()
        if range_alerter is not None:
            await range_alerter.stop()
        if keep_alive is not None:
            await keep_alive.stop()
        await refresher.stop()
        await account_manager.aclose()
        await http_client.aclose()
        await db.close()
        await bot.session.close()


def main() -> None:
    try:
        asyncio.run(_amain())
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
