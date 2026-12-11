"""hall slots: a to'yxona booking holds one hall in one session

`one_hall_event_per_day` let a to'yxona take one online booking a day, so its
small and big halls, or the morning nahor and the evening wedding, could never
be sold to two families on the same date. A booking now carries the hall and
session it holds (their CRM keys, and how they read when booked), and the
uniqueness moves to that slot. Cards the owner sold by phone get the same rule
on their own table, for the ones not tied to an online booking.

Live bookings already linked to a CRM card take its hall and session, so the
cards an owner arranged by hand keep their places. The downgrade restores the
per-day index and fails if a day by then holds two live events.

Revision ID: 1d2dc77e88dc
Revises: 4e2b22ef0dd5
Create Date: 2026-12-11 09:26:53.142982

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "1d2dc77e88dc"
down_revision: str | Sequence[str] | None = "4e2b22ef0dd5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("bookings", sa.Column("hall_key", sa.String(length=40), nullable=True))
    op.add_column("bookings", sa.Column("session_key", sa.String(length=40), nullable=True))
    op.add_column(
        "bookings", sa.Column("hall_info", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.add_column(
        "bookings",
        sa.Column("session_info", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.execute(
        """
        UPDATE bookings AS b
        SET hall_key = e.hall_key, session_key = e.session_key
        FROM hall_crm_events AS e
        WHERE e.booking_id = b.id
          AND b.kind = 'hall_event'
          AND b.status IN ('pending', 'confirmed', 'checked_in')
        """
    )
    op.drop_index(
        op.f("one_hall_event_per_day"),
        table_name="bookings",
        postgresql_where="(((kind)::text = 'hall_event'::text) AND ((status)::text = ANY ((ARRAY['pending'::character varying, 'confirmed'::character varying, 'checked_in'::character varying])::text[])))",
    )
    op.create_index(
        "one_hall_event_per_slot",
        "bookings",
        ["venue_id", "booking_date", "hall_key", "session_key"],
        unique=True,
        postgresql_where=sa.text(
            "kind = 'hall_event' AND status IN ('pending', 'confirmed', 'checked_in') AND hall_key IS NOT NULL"
        ),
    )
    op.create_index(
        "uq_hall_crm_events_slot",
        "hall_crm_events",
        ["venue_id", "event_date", "hall_key", "session_key"],
        unique=True,
        postgresql_where=sa.text(
            "deleted_at IS NULL AND booking_id IS NULL AND stage IN ('deposit', 'held', 'completed')"
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "uq_hall_crm_events_slot",
        table_name="hall_crm_events",
        postgresql_where=sa.text(
            "deleted_at IS NULL AND booking_id IS NULL AND stage IN ('deposit', 'held', 'completed')"
        ),
    )
    op.drop_index(
        "one_hall_event_per_slot",
        table_name="bookings",
        postgresql_where=sa.text(
            "kind = 'hall_event' AND status IN ('pending', 'confirmed', 'checked_in') AND hall_key IS NOT NULL"
        ),
    )
    op.create_index(
        op.f("one_hall_event_per_day"),
        "bookings",
        ["venue_id", "booking_date"],
        unique=True,
        postgresql_where="(((kind)::text = 'hall_event'::text) AND ((status)::text = ANY ((ARRAY['pending'::character varying, 'confirmed'::character varying, 'checked_in'::character varying])::text[])))",
    )
    op.drop_column("bookings", "session_info")
    op.drop_column("bookings", "hall_info")
    op.drop_column("bookings", "session_key")
    op.drop_column("bookings", "hall_key")
