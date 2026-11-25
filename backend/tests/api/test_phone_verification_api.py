"""Sign-up by a code sent to the number's Telegram, once Gateway is configured."""

from collections.abc import AsyncGenerator, Iterator

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.code_store import InMemoryCodeStore, set_code_store
from app.core.config import settings
from app.core.telegram_gateway import Delivery, set_code_sender
from tests.repositories import factories

PHONE = "+998901234500"


class RecordingSender:
    """Keeps the codes instead of sending them, and can play a number without Telegram."""

    def __init__(self) -> None:
        self.codes: dict[str, str] = {}
        self.without_telegram: set[str] = set()

    async def send(self, phone: str, code: str, ttl_seconds: int) -> Delivery:
        if phone in self.without_telegram:
            return Delivery.NO_TELEGRAM
        self.codes[phone] = code
        return Delivery.SENT


@pytest.fixture
def sender(monkeypatch: pytest.MonkeyPatch) -> Iterator[RecordingSender]:
    recorder = RecordingSender()
    monkeypatch.setattr(settings.telegram, "gateway_token", "test-token")
    set_code_sender(recorder)
    set_code_store(InMemoryCodeStore())
    yield recorder
    set_code_sender(None)


@pytest.fixture
async def client(api_client: AsyncClient, sender: RecordingSender) -> AsyncGenerator[AsyncClient]:
    yield api_client


def registration(token: str | None) -> dict[str, object]:
    return {
        "phone": PHONE,
        "first_name": "Aziz",
        "last_name": "Karimov",
        "password": "parol12345",
        "verification_token": token,
    }


async def verified_token(client: AsyncClient, sender: RecordingSender, purpose: str) -> str:
    sent = await client.post(
        "/api/v1/auth/phone/send-code", json={"phone": PHONE, "purpose": purpose}
    )
    assert sent.status_code == 200, sent.text
    verified = await client.post(
        "/api/v1/auth/phone/verify",
        json={"phone": PHONE, "purpose": purpose, "code": sender.codes[PHONE]},
    )
    assert verified.status_code == 200, verified.text
    token: str = verified.json()["verification_token"]
    return token


async def test_registration_needs_a_verified_number(
    client: AsyncClient, sender: RecordingSender
) -> None:
    refused = await client.post("/api/v1/auth/register", json=registration(None))
    assert refused.status_code == 403
    assert refused.json()["code"] == "phone_not_verified"

    token = await verified_token(client, sender, "register")
    created = await client.post("/api/v1/auth/register", json=registration(token))
    assert created.status_code == 201, created.text


async def test_a_token_is_spent_once(client: AsyncClient, sender: RecordingSender) -> None:
    token = await verified_token(client, sender, "register")
    first = await client.post("/api/v1/auth/register", json=registration(token))
    assert first.status_code == 201

    again = registration(token) | {"phone": "+998901234501"}
    second = await client.post("/api/v1/auth/register", json=again)
    assert second.status_code == 403


async def test_a_wrong_code_is_refused_and_five_burn_it(
    client: AsyncClient, sender: RecordingSender
) -> None:
    await client.post("/api/v1/auth/phone/send-code", json={"phone": PHONE, "purpose": "register"})
    wrong = "000000" if sender.codes[PHONE] != "000000" else "111111"
    statuses = []
    for _ in range(5):
        response = await client.post(
            "/api/v1/auth/phone/verify",
            json={"phone": PHONE, "purpose": "register", "code": wrong},
        )
        statuses.append(response.status_code)
    assert statuses == [422, 422, 422, 422, 429]

    # Burnt: even the right code no longer works.
    right = await client.post(
        "/api/v1/auth/phone/verify",
        json={"phone": PHONE, "purpose": "register", "code": sender.codes[PHONE]},
    )
    assert right.status_code == 422


async def test_a_second_code_waits_a_minute(client: AsyncClient, sender: RecordingSender) -> None:
    body = {"phone": PHONE, "purpose": "register"}
    assert (await client.post("/api/v1/auth/phone/send-code", json=body)).status_code == 200
    again = await client.post("/api/v1/auth/phone/send-code", json=body)
    assert again.status_code == 429
    assert again.json()["details"]["retry_after_seconds"] > 0


async def test_a_number_without_telegram_is_told_so(
    client: AsyncClient, sender: RecordingSender
) -> None:
    sender.without_telegram.add(PHONE)
    response = await client.post(
        "/api/v1/auth/phone/send-code", json={"phone": PHONE, "purpose": "register"}
    )
    assert response.status_code == 422
    assert response.json()["code"] == "phone_has_no_telegram"


async def test_a_forgotten_password_is_reset_by_code(
    client: AsyncClient, sender: RecordingSender, session: AsyncSession
) -> None:
    token = await verified_token(client, sender, "register")
    assert (await client.post("/api/v1/auth/register", json=registration(token))).status_code == 201

    # The minute between two codes to one number, passed.
    set_code_store(InMemoryCodeStore())
    reset_token = await verified_token(client, sender, "reset_password")
    reset = await client.post(
        "/api/v1/auth/password/reset",
        json={"phone": PHONE, "verification_token": reset_token, "new_password": "yangi12345"},
    )
    assert reset.status_code == 200, reset.text

    old = await client.post("/api/v1/auth/login", json={"phone": PHONE, "password": "parol12345"})
    new = await client.post("/api/v1/auth/login", json={"phone": PHONE, "password": "yangi12345"})
    assert (old.status_code, new.status_code) == (403, 200)


async def test_a_passwordless_account_needs_a_code_to_sign_in(
    client: AsyncClient, sender: RecordingSender, session: AsyncSession
) -> None:
    """Made through Telegram, number shared later, no password: the number alone
    must not open it."""
    user = await factories.make_user(session)
    user.phone = PHONE
    user.password_hash = None
    await session.flush()

    bare = await client.post("/api/v1/auth/login", json={"phone": PHONE})
    assert bare.status_code == 403

    token = await verified_token(client, sender, "login")
    signed_in = await client.post(
        "/api/v1/auth/login", json={"phone": PHONE, "verification_token": token}
    )
    assert signed_in.status_code == 200, signed_in.text


async def test_without_gateway_registration_needs_no_code(api_client: AsyncClient) -> None:
    """Locally and in the rest of the suite verification is off."""
    created = await api_client.post("/api/v1/auth/register", json=registration(None))
    assert created.status_code == 201, created.text
