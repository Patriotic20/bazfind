from datetime import date
from enum import StrEnum

from pydantic import BaseModel

from app.modules.hall_crm.schemas.settings import HallSchema, HallSessionSchema


class HallSlotStatus(StrEnum):
    BOOKED = "booked"
    CLOSED = "closed"


class HallSlotUnavailable(BaseModel):
    """Band (`booked`) yoki yopiq (`closed`) katak: kun, zal va seans."""

    date: date
    hall_key: str
    session_key: str
    status: HallSlotStatus


class HallAvailabilityRead(BaseModel):
    """To'yxona zallari va seanslari, hamda oraliqdagi band yoki yopiq kataklar.

    Ro'yxatda yo'q katak — bo'sh. Mijoz ismi, telefoni yoki yopish sababi
    qaytarilmaydi. O'tgan va `min_advance_booking_days` ichidagi kunlar kirmaydi.
    """

    venue_id: int
    halls: list[HallSchema]
    sessions: list[HallSessionSchema]
    unavailable: list[HallSlotUnavailable]
