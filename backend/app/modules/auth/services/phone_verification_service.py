"""Proving a phone number is the caller's: a code to its Telegram, then a token.

Three keys per number, all short-lived: the code (as a hash, with its tries),
a cooldown between sends and an hourly send count. A correct code is traded for
a verification token, and that token — not the code — is what registration,
a password reset or a passwordless sign-in spends. It is single-use and bound to
the number and the purpose it was issued for.

Switched off while no Gateway token is configured: `required` is False and the
callers skip the check, which keeps local runs and the suite working without a
phone. Deployed with a token, the check cannot be skipped.
"""

import hashlib
import hmac
import json
import secrets

from app.core.code_store import get_code_store
from app.core.config import settings
from app.core.exceptions import (
    InvalidCodeError,
    PhoneHasNoTelegramError,
    PhoneNotVerifiedError,
    TooManyAttemptsError,
    VerificationUnavailableError,
)
from app.core.telegram_gateway import Delivery, get_code_sender
from app.modules.auth.enums import VerificationPurpose

CODE_LENGTH = 6
CODE_TTL_SECONDS = 300
MAX_CODE_TRIES = 5
RESEND_AFTER_SECONDS = 60
MAX_SENDS_PER_HOUR = 5
TOKEN_TTL_SECONDS = 900


def _digest(code: str) -> str:
    """Keyed, so a leaked store does not hand out codes by brute-forcing a hash."""
    return hmac.new(
        settings.security.secret_key.encode(), code.encode(), hashlib.sha256
    ).hexdigest()


class PhoneVerificationService:
    def __init__(self) -> None:
        self.store = get_code_store()

    @staticmethod
    def required() -> bool:
        return settings.telegram.verifies_phones

    async def send_code(self, phone: str, purpose: VerificationPurpose) -> int:
        """Send a fresh code and return the seconds until another may be sent."""
        cooldown_key = f"pv:cooldown:{phone}"
        wait = await self.store.ttl(cooldown_key)
        if wait:
            raise TooManyAttemptsError(
                f"Yangi kodni {wait} soniyadan keyin so'rash mumkin",
                details={"retry_after_seconds": wait},
            )
        if await self.store.incr(f"pv:hourly:{phone}", 3600) > MAX_SENDS_PER_HOUR:
            raise TooManyAttemptsError("Bir soatda juda ko'p kod so'raldi. Keyinroq urinib ko'ring")

        code = "".join(secrets.choice("0123456789") for _ in range(CODE_LENGTH))
        delivery = await get_code_sender().send(phone, code, CODE_TTL_SECONDS)
        if delivery is Delivery.NO_TELEGRAM:
            raise PhoneHasNoTelegramError()
        if delivery is not Delivery.SENT:
            raise VerificationUnavailableError()

        await self.store.set(
            f"pv:code:{purpose}:{phone}",
            json.dumps({"digest": _digest(code), "tries": 0}),
            CODE_TTL_SECONDS,
        )
        await self.store.set(cooldown_key, "1", RESEND_AFTER_SECONDS)
        return RESEND_AFTER_SECONDS

    async def verify_code(self, phone: str, purpose: VerificationPurpose, code: str) -> str:
        """A right code becomes a single-use token; five wrong ones burn the code."""
        key = f"pv:code:{purpose}:{phone}"
        raw = await self.store.get(key)
        if raw is None:
            raise InvalidCodeError()
        entry = json.loads(raw)
        if not hmac.compare_digest(entry["digest"], _digest(code.strip())):
            entry["tries"] += 1
            if entry["tries"] >= MAX_CODE_TRIES:
                await self.store.delete(key)
                raise TooManyAttemptsError(
                    "Kod juda ko'p marta noto'g'ri kiritildi. Yangi kod so'rang"
                )
            ttl = await self.store.ttl(key)
            await self.store.set(key, json.dumps(entry), max(ttl, 1))
            raise InvalidCodeError()

        await self.store.delete(key)
        token = secrets.token_urlsafe(24)
        await self.store.set(f"pv:token:{token}", f"{purpose}:{phone}", TOKEN_TTL_SECONDS)
        return token

    async def consume(self, token: str | None, phone: str, purpose: VerificationPurpose) -> None:
        """Spend a verification token on this number and purpose, or refuse."""
        if not token:
            raise PhoneNotVerifiedError()
        key = f"pv:token:{token}"
        bound = await self.store.get(key)
        if bound != f"{purpose}:{phone}":
            raise PhoneNotVerifiedError()
        await self.store.delete(key)
