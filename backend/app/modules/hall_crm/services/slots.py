"""Pure helpers for halls and sessions — no database, no session."""

from collections.abc import Iterable
from datetime import time

from app.modules.hall_crm.models import ALL_KEY, HallBlock, HallEvent
from app.modules.hall_crm.schemas import HallSettingsRead

Slot = tuple[str, str]


def _minutes(clock: str | time) -> int:
    if isinstance(clock, time):
        return clock.hour * 60 + clock.minute
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


def session_for(settings: HallSettingsRead, start: time) -> str:
    """The session a start time falls in, or the one starting nearest to it."""
    at = _minutes(start)
    for session in settings.sessions:
        if _minutes(session.starts_at) <= at < _minutes(session.ends_at):
            return session.key
    return min(settings.sessions, key=lambda s: abs(_minutes(s.starts_at) - at)).key


def taken_slots(
    settings: HallSettingsRead, events: Iterable[HallEvent], blocks: Iterable[HallBlock]
) -> set[Slot]:
    """Slots owned by a booked card or closed by hand, for one day."""
    taken: set[Slot] = {(event.hall_key, event.session_key) for event in events}
    for block in blocks:
        taken |= block_slots(settings, block.hall_key, block.session_key)
    return taken


def block_slots(settings: HallSettingsRead, hall_key: str, session_key: str) -> set[Slot]:
    """The slots a closing covers, with `all` spread over every hall or session."""
    halls = [hall.key for hall in settings.halls] if hall_key == ALL_KEY else [hall_key]
    sessions = (
        [session.key for session in settings.sessions] if session_key == ALL_KEY else [session_key]
    )
    return {(hall, session) for hall in halls for session in sessions}


def all_slots(settings: HallSettingsRead) -> set[Slot]:
    return {(hall.key, session.key) for hall in settings.halls for session in settings.sessions}
