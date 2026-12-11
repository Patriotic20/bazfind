from collections.abc import Sequence
from datetime import date as date_type
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database.mixins import utcnow_naive
from app.core.exceptions import (
    HallSlotClosedError,
    HallSlotTakenError,
    NotFoundError,
    ValidationFailedError,
)
from app.modules.hall_crm.schemas import (
    HallAvailabilityRead,
    HallSettingsRead,
    HallSlotStatus,
    HallSlotUnavailable,
)
from app.modules.hall_crm.services.hall_settings_service import HallSettingsService
from app.modules.hall_crm.services.occupancy import HallOccupancy
from app.modules.hall_crm.services.slots import all_slots
from app.modules.venues.enums import VenueStatus, VenueTypeSlug

# The widest window one calendar request may ask for.
MAX_RANGE_DAYS = 186


def _days(date_from: date_type, date_to: date_type) -> list[date_type]:
    return [date_from + timedelta(days=n) for n in range((date_to - date_from).days + 1)]


class HallAvailabilityService:
    """What the customer app is told about halls, sessions and their days."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.occupancy = HallOccupancy(session)
        self.settings = HallSettingsService(session)

    async def grid(
        self, venue_id: int, date_from: date_type, date_to: date_type
    ) -> HallAvailabilityRead:
        """Every hall and session, and the cells of the window that are booked
        or closed. Past days and those inside the notice period are left out:
        the app greys them itself and a booking re-checks them anyway."""
        if date_to < date_from or (date_to - date_from).days >= MAX_RANGE_DAYS:
            raise ValidationFailedError(
                f"Oraliq noto'g'ri: `date_from` <= `date_to`, ko'pi bilan {MAX_RANGE_DAYS} kun"
            )
        venue = await self.settings.require_venue(venue_id)
        if venue.venue_type != VenueTypeSlug.TOYXONA or venue.status != VenueStatus.ACTIVE:
            raise NotFoundError("To'yxona topilmadi")

        if await self.occupancy.expire_unanswered(venue_id):
            await self.session.commit()
        settings = await self.settings.settings_in_transaction(venue_id)

        first_bookable = utcnow_naive().date() + timedelta(days=venue.min_advance_booking_days)
        start = max(date_from, first_bookable)
        unavailable: list[HallSlotUnavailable] = []
        if start <= date_to:
            taken = await self.occupancy.taken(venue_id, start, date_to)
            closed = await self.occupancy.closed(venue_id, start, date_to, settings)
            whole_days = await self.occupancy.unslotted_days(venue_id, start, date_to)
            closed_weekdays = await self.occupancy.closed_weekdays(venue_id)
            every = all_slots(settings)
            for day in _days(start, date_to):
                booked = every if day in whole_days else taken.get(day, set())
                shut = every if day.weekday() in closed_weekdays else closed.get(day, set())
                for hall in settings.halls:
                    for session in settings.sessions:
                        slot = (hall.key, session.key)
                        if slot in booked:
                            status = HallSlotStatus.BOOKED
                        elif slot in shut:
                            status = HallSlotStatus.CLOSED
                        else:
                            continue
                        unavailable.append(
                            HallSlotUnavailable(
                                date=day, hall_key=hall.key, session_key=session.key, status=status
                            )
                        )
        return HallAvailabilityRead(
            venue_id=venue_id,
            halls=settings.halls,
            sessions=settings.sessions,
            unavailable=unavailable,
        )

    async def closed_dates(
        self, venue_id: int, date_from: date_type, date_to: date_type
    ) -> Sequence[date_type]:
        """Days with no slot left at all — every hall in every session booked or
        closed — for the app that still picks a whole day. One booked hall no
        longer closes the day."""
        taken = await self.occupancy.taken(venue_id, date_from, date_to)
        whole_days = await self.occupancy.unslotted_days(venue_id, date_from, date_to)
        # A hall that does not use the CRM pays two or three empty queries here.
        settings = await self.settings.settings_in_transaction(venue_id)
        closed = await self.occupancy.closed(venue_id, date_from, date_to, settings)
        every = all_slots(settings)
        days = set(whole_days)
        for day in set(taken) | set(closed):
            if every <= taken.get(day, set()) | closed.get(day, set()):
                days.add(day)
        return sorted(days)

    async def require_slot(
        self,
        venue_id: int,
        settings: HallSettingsRead,
        day: date_type,
        hall_key: str,
        session_key: str,
        *,
        exclude_booking_id: int | None = None,
        exclude_uid: str | None = None,
    ) -> None:
        """Refuse a slot that is taken or closed. The caller holds the day's lock."""
        slot = (hall_key, session_key)
        if day in await self.occupancy.unslotted_days(venue_id, day, day):
            raise HallSlotTakenError()
        taken = await self.occupancy.taken(
            venue_id, day, day, exclude_booking_id=exclude_booking_id, exclude_uid=exclude_uid
        )
        if slot in taken.get(day, set()):
            raise HallSlotTakenError()
        closed = await self.occupancy.closed(venue_id, day, day, settings)
        if slot in closed.get(day, set()):
            raise HallSlotClosedError()
