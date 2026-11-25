"""Verification codes delivered to a phone's Telegram through Telegram Gateway.

A protocol with a logging default, like the push sender: nothing in the domain
imports the HTTP client, the suite substitutes a recorder, and with no gateway
token configured the code is only logged — which is what a local run wants.

The code is ours, generated and checked by the API; Gateway only carries it.
That keeps checking free of a network call and lets another channel (SMS)
deliver the same code later without changing anything upstream.
"""

import logging
from enum import StrEnum
from typing import Protocol

import httpx

from app.core.config import settings

logger = logging.getLogger("app.telegram_gateway")

GATEWAY_API = "https://gatewayapi.telegram.org"


class Delivery(StrEnum):
    SENT = "sent"
    # The number has no Telegram account, so nothing can reach it this way.
    NO_TELEGRAM = "no_telegram"
    FAILED = "failed"


class CodeSender(Protocol):
    async def send(self, phone: str, code: str, ttl_seconds: int) -> Delivery: ...


class LoggingCodeSender:
    """For local runs: the code goes to the log instead of to a phone."""

    async def send(self, phone: str, code: str, ttl_seconds: int) -> Delivery:
        logger.info("Tasdiqlash kodi %s uchun: %s", phone, code)
        return Delivery.SENT


class TelegramGatewaySender:
    """`checkSendAbility`, then `sendVerificationMessage` with our own code.

    Asking first is what tells "no Telegram on this number" apart from a broken
    request, and passing its `request_id` on means the check is not paid for twice.
    """

    def __init__(self, token: str) -> None:
        self.token = token

    async def send(self, phone: str, code: str, ttl_seconds: int) -> Delivery:
        headers = {"Authorization": f"Bearer {self.token}"}
        try:
            async with httpx.AsyncClient(
                base_url=GATEWAY_API, headers=headers, timeout=10
            ) as client:
                ability = (
                    await client.post("/checkSendAbility", json={"phone_number": phone})
                ).json()
                if not ability.get("ok"):
                    error = str(ability.get("error", ""))
                    logger.info("Gateway checkSendAbility %s: %s", phone, error)
                    return Delivery.NO_TELEGRAM if "PHONE_NUMBER" in error else Delivery.FAILED
                sent = (
                    await client.post(
                        "/sendVerificationMessage",
                        json={
                            "phone_number": phone,
                            "request_id": ability["result"]["request_id"],
                            "code": code,
                            "ttl": ttl_seconds,
                        },
                    )
                ).json()
        except (httpx.HTTPError, ValueError, KeyError) as error:
            logger.warning("Gateway so'rovi bajarilmadi: %s", error)
            return Delivery.FAILED
        if not sent.get("ok"):
            logger.warning("Gateway sendVerificationMessage %s: %s", phone, sent.get("error"))
            return Delivery.FAILED
        return Delivery.SENT


_sender: CodeSender | None = None


def get_code_sender() -> CodeSender:
    """The Gateway when a token is configured, the log otherwise."""
    if _sender is not None:
        return _sender
    if settings.telegram.gateway_token:
        return TelegramGatewaySender(settings.telegram.gateway_token)
    return LoggingCodeSender()


def set_code_sender(sender: CodeSender | None) -> None:
    global _sender
    _sender = sender
