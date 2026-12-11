"""Halls and sessions as the customer books them: the public calendar, booking a
named hall in a named session, and one slot never sold twice.

Each test is one row of the acceptance table in the mini app's
docs/backend-hall-availability.md.
"""

from datetime import date, timedelta
from typing import Any

from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database.mixins import utcnow_naive
from app.modules.bookings.models import Booking
from app.modules.venues.models import Venue
from tests.api.conftest import auth_header
from tests.api.test_hall_crm_api import BASE, event_body, hall, settings_body
from tests.repositories import factories

DAY = utcnow_naive().date() + timedelta(days=20)
SESSIONS = [
    {"key": "nahor", "label": "Nahor osh", "starts_at": "06:00", "ends_at": "10:00"},
    {"key": "kunduzgi", "label": "Kunduzi", "starts_at": "11:00", "ends_at": "16:00"},
    {"key": "kechki", "label": "Kechqurun", "starts_at": "18:00", "ends_at": "23:00"},
]
HALLS = [
    {"key": "kichik", "name": "Kichik zal", "capacity": 150},
    {"key": "katta", "name": "Katta zal", "capacity": 300},
]


async def toyxona(api_client: AsyncClient, session: AsyncSession) -> tuple[Venue, dict[str, str]]:
    _group, venue, owner = await hall(session)
    saved = await api_client.put(
        f"{BASE}/settings",
        params={"venue_id": venue.id},
        json=settings_body(halls=HALLS, sessions=SESSIONS),
        headers=owner,
    )
    assert saved.status_code == 200, saved.text
    return venue, owner


async def grid(api_client: AsyncClient, venue: Venue, day: date = DAY) -> dict[str, str]:
    response = await api_client.get(
        f"/api/v1/venues/{venue.id}/halls/availability",
        params={"date_from": day.isoformat(), "date_to": day.isoformat()},
    )
    assert response.status_code == 200, response.text
    return {
        f"{u['hall_key']}/{u['session_key']}": u["status"] for u in response.json()["unavailable"]
    }


async def closed_days(api_client: AsyncClient, venue: Venue) -> list[str]:
    response = await api_client.get(
        f"/api/v1/venues/{venue.id}/availability",
        params={"date_from": DAY.isoformat(), "date_to": DAY.isoformat()},
    )
    dates: list[str] = response.json()["dates"]
    return dates


def booking(venue: Venue, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "venue_id": venue.id,
        "booking_date": DAY.isoformat(),
        "start_time": "18:00:00",
        "end_time": "23:00:00",
        "guests_count": 120,
        "contact_name": "Aziz Karimov",
        "contact_phone": "+998901234567",
        "hall_key": "kichik",
        "session_key": "kechki",
    }
    body.update(overrides)
    return body


async def book(api_client: AsyncClient, session: AsyncSession, body: dict[str, Any]) -> Any:
    guest = await factories.make_user(session)
    return await api_client.post("/api/v1/bookings/hall", json=body, headers=auth_header(guest.id))


async def test_1_a_deposit_takes_its_hall_and_session_only(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    venue, owner = await toyxona(api_client, session)
    card = event_body(DAY, stage="deposit", hall_key="kichik", session_key="kechki", guests=120)
    assert (
        await api_client.put(
            f"{BASE}/events/c1", params={"venue_id": venue.id}, json=card, headers=owner
        )
    ).status_code == 200

    assert await grid(api_client, venue) == {"kichik/kechki": "booked"}
    assert await closed_days(api_client, venue) == []


async def test_2_a_card_before_the_deposit_holds_nothing(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    venue, owner = await toyxona(api_client, session)
    card = event_body(DAY, stage="viewed", hall_key="kichik", session_key="kechki", guests=120)
    await api_client.put(
        f"{BASE}/events/c1", params={"venue_id": venue.id}, json=card, headers=owner
    )

    assert await grid(api_client, venue) == {}


async def test_3_to_5_closing_a_hall_then_everything_then_reopening(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    venue, owner = await toyxona(api_client, session)
    params = {"venue_id": venue.id}
    small = {"block_date": DAY.isoformat(), "hall_key": "kichik", "session_key": "all"}
    assert (
        await api_client.put(f"{BASE}/blocks/b1", params=params, json=small, headers=owner)
    ).status_code == 200
    assert await grid(api_client, venue) == {f"kichik/{s['key']}": "closed" for s in SESSIONS}

    every = {"block_date": DAY.isoformat(), "hall_key": "all", "session_key": "all"}
    await api_client.put(f"{BASE}/blocks/b2", params=params, json=every, headers=owner)
    assert len(await grid(api_client, venue)) == len(HALLS) * len(SESSIONS)
    assert await closed_days(api_client, venue) == [DAY.isoformat()]

    for uid in ("b1", "b2"):
        await api_client.delete(f"{BASE}/blocks/{uid}", params=params, headers=owner)
    assert await grid(api_client, venue) == {}


async def test_6_one_slot_is_sold_once_and_the_rest_of_the_day_stays_open(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    venue, _owner = await toyxona(api_client, session)
    first = await book(api_client, session, booking(venue))
    second = await book(api_client, session, booking(venue))
    nahor = await book(
        api_client,
        session,
        booking(venue, session_key="nahor", start_time="06:00:00", end_time="10:00:00"),
    )

    assert first.status_code == 201, first.text
    assert (second.status_code, second.json()["code"]) == (409, "hall_slot_taken")
    # The morning plov in the same hall is a slot of its own.
    assert nahor.status_code == 201, nahor.text
    assert await grid(api_client, venue) == {"kichik/kechki": "booked", "kichik/nahor": "booked"}


async def test_8_more_guests_than_the_hall_seats(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    venue, _owner = await toyxona(api_client, session)
    response = await book(api_client, session, booking(venue, guests_count=151))

    assert response.status_code == 422
    assert response.json()["code"] == "hall_capacity_exceeded"
    assert response.json()["details"] == {"capacity": 150}


async def test_9_a_cancelled_booking_frees_its_slot(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    venue, _owner = await toyxona(api_client, session)
    guest = await factories.make_user(session)
    created = await api_client.post(
        "/api/v1/bookings/hall", json=booking(venue), headers=auth_header(guest.id)
    )
    booking_id = created.json()["booking"]["id"]

    cancelled = await api_client.post(
        f"/api/v1/bookings/{booking_id}/cancel", json={}, headers=auth_header(guest.id)
    )
    assert cancelled.status_code == 200, cancelled.text
    assert await grid(api_client, venue) == {}
    assert (await book(api_client, session, booking(venue))).status_code == 201


async def test_10_a_hall_without_its_session_is_refused(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    venue, _owner = await toyxona(api_client, session)
    body = booking(venue)
    del body["session_key"]

    assert (await book(api_client, session, body)).status_code == 422


async def test_11_an_old_app_gets_the_smallest_free_hall_and_sees_it(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    venue, _owner = await toyxona(api_client, session)
    body = booking(venue, guests_count=120)
    del body["hall_key"], body["session_key"]

    first = await book(api_client, session, body)
    second = await book(api_client, session, body)
    third = await book(api_client, session, body)

    assert first.json()["booking"]["hall"]["key"] == "kichik"
    assert first.json()["booking"]["session"]["key"] == "kechki"
    # The small hall is taken, so the next family gets the big one, then none.
    assert second.json()["booking"]["hall"]["key"] == "katta"
    assert third.status_code == 409


async def test_12_the_calendar_names_nobody(api_client: AsyncClient, session: AsyncSession) -> None:
    venue, _owner = await toyxona(api_client, session)
    await book(api_client, session, booking(venue))
    raw = (
        await api_client.get(
            f"/api/v1/venues/{venue.id}/halls/availability",
            params={"date_from": DAY.isoformat(), "date_to": DAY.isoformat()},
        )
    ).text

    assert "Aziz" not in raw and "+998901234567" not in raw


async def test_13_a_draft_venue_or_a_restaurant_has_no_calendar(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    venue, _owner = await toyxona(api_client, session)
    restaurant = await factories.make_venue(session)
    await session.execute(update(Venue).where(Venue.id == venue.id).values(status="draft"))
    for venue_id in (venue.id, restaurant.id):
        response = await api_client.get(
            f"/api/v1/venues/{venue_id}/halls/availability",
            params={"date_from": DAY.isoformat(), "date_to": DAY.isoformat()},
        )
        assert response.status_code == 404


async def test_14_a_held_slot_cannot_be_closed(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    venue, owner = await toyxona(api_client, session)
    await book(api_client, session, booking(venue))
    response = await api_client.put(
        f"{BASE}/blocks/b1",
        params={"venue_id": venue.id},
        json={"block_date": DAY.isoformat(), "hall_key": "all", "session_key": "kechki"},
        headers=owner,
    )

    assert response.status_code == 409
    assert response.json()["details"]["slots"] == [{"hall_key": "kichik", "session_key": "kechki"}]


async def test_an_unanswered_request_lets_go_after_two_days(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    venue, _owner = await toyxona(api_client, session)
    created = await book(api_client, session, booking(venue))
    booking_id = created.json()["booking"]["id"]
    await session.execute(
        update(Booking)
        .where(Booking.id == booking_id)
        .values(created_at=utcnow_naive() - timedelta(hours=49))
    )

    assert await grid(api_client, venue) == {}
    assert (await book(api_client, session, booking(venue))).status_code == 201


async def test_moving_a_linked_card_moves_its_booking(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    venue, owner = await toyxona(api_client, session)
    created = await book(api_client, session, booking(venue))
    booking_id = created.json()["booking"]["id"]
    params = {"venue_id": venue.id}
    cards = (await api_client.get(f"{BASE}/events", params=params, headers=owner)).json()
    card = next(c for c in cards if c["uid"] == f"bazmly-{booking_id}")

    moved = {**card, "hall_key": "katta"}
    for read_only in (
        "uid",
        "created_at",
        "updated_at",
        "booking_id",
        "booking_status",
        "id",
        "venue_id",
    ):
        moved.pop(read_only, None)
    response = await api_client.put(
        f"{BASE}/events/{card['uid']}", params=params, json=moved, headers=owner
    )

    assert response.status_code == 200, response.text
    assert await grid(api_client, venue) == {"katta/kechki": "booked"}


async def test_a_hall_with_future_bookings_cannot_be_removed(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    venue, owner = await toyxona(api_client, session)
    await book(api_client, session, booking(venue))
    response = await api_client.put(
        f"{BASE}/settings",
        params={"venue_id": venue.id},
        json=settings_body(halls=[HALLS[1]], sessions=SESSIONS),
        headers=owner,
    )

    assert response.status_code == 409
    assert response.json()["code"] == "hall_in_use"
    assert response.json()["details"]["dates"] == [DAY.isoformat()]
