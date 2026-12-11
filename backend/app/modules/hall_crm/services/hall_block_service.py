from collections.abc import Sequence
from datetime import date as date_type

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import get_availability_cache, venue_availability_prefix
from app.core.exceptions import HallSlotTakenError, NotFoundError
from app.modules.hall_crm.models import HallBlock
from app.modules.hall_crm.repositories import HallBlockRepository
from app.modules.hall_crm.schemas import HallBlockRead, HallBlockWrite
from app.modules.hall_crm.services.hall_settings_service import HallSettingsService
from app.modules.hall_crm.services.occupancy import HallOccupancy
from app.modules.hall_crm.services.slots import block_slots
from app.modules.venues.repositories import VenueRepository


class HallBlockService:
    """Closing and reopening slots by hand. Writes are upserts by client id and
    deletes are idempotent, so a retried request lands once."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.blocks = HallBlockRepository(session)
        self.venues = VenueRepository(session)
        self.occupancy = HallOccupancy(session)

    async def list(
        self, venue_id: int, date_from: date_type | None, date_to: date_type | None
    ) -> Sequence[HallBlockRead]:
        await self._require_venue(venue_id)
        rows = await self.blocks.list_for_venue(venue_id, date_from, date_to)
        return [HallBlockRead.model_validate(row) for row in rows]

    async def put(self, venue_id: int, uid: str, payload: HallBlockWrite) -> HallBlockRead:
        await self._require_venue(venue_id)
        await self._guard_free(venue_id, payload)
        block = await self.blocks.get_by_uid(venue_id, uid)
        if block is None:
            block = await self.blocks.create(
                HallBlock(venue_id=venue_id, uid=uid, **payload.model_dump())
            )
        else:
            for field, value in payload.model_dump().items():
                setattr(block, field, value)
            block = await self.blocks.save(block)
        await self.session.commit()
        await get_availability_cache().invalidate(venue_availability_prefix(venue_id))
        return HallBlockRead.model_validate(block)

    async def delete(self, venue_id: int, uid: str) -> None:
        await self._require_venue(venue_id)
        block = await self.blocks.get_by_uid(venue_id, uid)
        if block is None:
            return
        await self.blocks.delete(block.id)
        await self.session.commit()
        await get_availability_cache().invalidate(venue_availability_prefix(venue_id))

    async def _guard_free(self, venue_id: int, payload: HallBlockWrite) -> None:
        """A slot a family holds cannot be closed under them — with `all`, not if
        any slot it covers is held; `details.slots` names them."""
        await self.occupancy.lock_day(venue_id, payload.block_date)
        settings = await HallSettingsService(self.session).settings_in_transaction(venue_id)
        covered = block_slots(settings, payload.hall_key, payload.session_key)
        taken = await self.occupancy.taken(venue_id, payload.block_date, payload.block_date)
        held = sorted(covered & taken.get(payload.block_date, set()))
        if held:
            raise HallSlotTakenError(
                "Bu joyda bron bor — yopib bo'lmaydi",
                details={"slots": [{"hall_key": h, "session_key": s} for h, s in held]},
            )

    async def _require_venue(self, venue_id: int) -> None:
        if await self.venues.get_by_id(venue_id) is None:
            raise NotFoundError("Muassasa topilmadi")
