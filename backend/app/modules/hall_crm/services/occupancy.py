"""Which halls and sessions of which days are taken — the one answer every path
asks: an online booking, a card the owner moves to a deposit, a slot the owner
closes, and the calendar the customer sees.

A slot is held by a live online booking that names it, or by an owner's own
card once its deposit is in. A card tied to an online booking does not count
twice: the booking holds the slot, and the card follows it.

Each write takes a transaction-scoped advisory lock on its venue and day before
it checks, so two requests for one slot are decided one after the other. The
unique indexes on both tables are the backstop for the cases a lock cannot see.
"""

import hashlib
from collections import defaultdict
from datetime import date as date_type
from datetime import timedelta

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database.mixins import utcnow_naive
from app.modules.bookings.enums import BookingStatus
from app.modules.bookings.repositories import BookingRepository
from app.modules.hall_crm.repositories import HallBlockRepository, HallEventRepository
from app.modules.hall_crm.schemas import HallSettingsRead
from app.modules.hall_crm.services.slots import Slot, block_slots
from app.modules.venues.models import VenueWorkingHours

# How long a hall request waits for the venue's answer before it lets go of
# its slot.
ANSWER_WINDOW = timedelta(hours=48)


def _lock_key(venue_id: int, day: date_type) -> int:
    digest = hashlib.blake2b(f"hall:{venue_id}:{day.isoformat()}".encode(), digest_size=8)
    return int.from_bytes(digest.digest(), "big", signed=True)


class HallOccupancy:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.bookings = BookingRepository(session)
        self.events = HallEventRepository(session)
        self.blocks = HallBlockRepository(session)

    async def lock_day(self, venue_id: int, day: date_type) -> None:
        """Held until the transaction ends; every slot write takes it first."""
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(:key)"), {"key": _lock_key(venue_id, day)}
        )

    async def expire_unanswered(self, venue_id: int) -> bool:
        """Expire the venue's hall requests left unanswered past the window.

        There is no scheduler, so this runs where the answer matters — before a
        slot is read or taken. Returns whether anything changed.
        """
        now = utcnow_naive()
        expired = await self.bookings.expire_unanswered_hall_events(
            venue_id, now - ANSWER_WINDOW, now
        )
        for booking_id in expired:
            await self.bookings.record_status_change(
                booking_id,
                BookingStatus.PENDING,
                BookingStatus.EXPIRED,
                comment="To'yxona 48 soat ichida javob bermadi",
            )
        return bool(expired)

    async def taken(
        self,
        venue_id: int,
        date_from: date_type,
        date_to: date_type,
        *,
        exclude_booking_id: int | None = None,
        exclude_uid: str | None = None,
    ) -> dict[date_type, set[Slot]]:
        taken: dict[date_type, set[Slot]] = defaultdict(set)
        for day, hall, session in await self.bookings.list_hall_slots(
            venue_id, date_from, date_to, exclude_booking_id
        ):
            taken[day].add((hall, session))
        for event in await self.events.list_booked(venue_id, date_from, date_to):
            if event.booking_id is None and event.uid != exclude_uid:
                taken[event.event_date].add((event.hall_key, event.session_key))
        return taken

    async def closed(
        self, venue_id: int, date_from: date_type, date_to: date_type, settings: HallSettingsRead
    ) -> dict[date_type, set[Slot]]:
        closed: dict[date_type, set[Slot]] = defaultdict(set)
        for block in await self.blocks.list_for_venue(venue_id, date_from, date_to):
            closed[block.block_date] |= block_slots(settings, block.hall_key, block.session_key)
        return closed

    async def unslotted_days(
        self, venue_id: int, date_from: date_type, date_to: date_type
    ) -> set[date_type]:
        return await self.bookings.list_unslotted_hall_days(venue_id, date_from, date_to)

    async def closed_weekdays(self, venue_id: int) -> set[int]:
        result = await self.session.execute(
            select(VenueWorkingHours.weekday).where(
                VenueWorkingHours.venue_id == venue_id, VenueWorkingHours.is_closed.is_(True)
            )
        )
        return set(result.scalars().all())
