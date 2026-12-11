"""The one customer-facing hall route: which halls and sessions are free."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.core.dependencies import SessionDep
from app.modules.hall_crm.schemas import HallAvailabilityRead
from app.modules.hall_crm.services import HallAvailabilityService

router = APIRouter(prefix="/v1/venues", tags=["venues"])


@router.get(
    "/{venue_id}/halls/availability",
    response_model=HallAvailabilityRead,
    operation_id="venues_hall_availability",
    summary="Zal va seanslar bandligi",
    description=(
        "To'yxona zallari, seanslari (masalan Nahor osh, Kunduzi, Kechqurun) va "
        "oraliqdagi band (`booked`) yoki yopiq (`closed`) kataklar. Ro'yxatda yo'q "
        "katak — bo'sh. Oraliq ko'pi bilan 186 kun. To'yxona bo'lmasa yoki faol "
        "bo'lmasa — 404."
    ),
)
async def hall_availability(
    session: SessionDep,
    venue_id: Annotated[int, Path(ge=1)],
    date_from: Annotated[date, Query()],
    date_to: Annotated[date, Query()],
) -> HallAvailabilityRead:
    return await HallAvailabilityService(session).grid(venue_id, date_from, date_to)
