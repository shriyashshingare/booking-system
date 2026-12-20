"""Domain logic: availability, booking, cancellation, reminders, ICS. Times stored in UTC."""
from __future__ import annotations

import os
import secrets
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool

UTC = UTC
SLOT_STEP = timedelta(minutes=15)
CANCEL_WINDOW = timedelta(hours=24)
REMINDERS = [timedelta(hours=24), timedelta(hours=2)]


class Base(DeclarativeBase):
    pass


class Provider(Base):
    __tablename__ = "providers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    tz: Mapped[str] = mapped_column(String(40))
    # {"mon": [["09:00","12:00"],["13:00","17:00"]], ...}: gaps are breaks
    hours: Mapped[dict] = mapped_column(JSON)
    blocked_dates: Mapped[list] = mapped_column(JSON, default=list)


class Service(Base):
    __tablename__ = "services"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    minutes: Mapped[int] = mapped_column(Integer)
    buffer_minutes: Mapped[int] = mapped_column(Integer, default=0)
    price_cents: Mapped[int] = mapped_column(Integer, default=0)


class Booking(Base):
    __tablename__ = "bookings"
    id: Mapped[int] = mapped_column(primary_key=True)
    ref: Mapped[str] = mapped_column(String(12), unique=True)
    provider_id: Mapped[int] = mapped_column(ForeignKey("providers.id"), index=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id"))
    customer_name: Mapped[str] = mapped_column(String(120))
    customer_email: Mapped[str] = mapped_column(String(255))
    start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # includes buffer
    status: Mapped[str] = mapped_column(String(12), default="confirmed")
    reminders_sent: Mapped[list] = mapped_column(JSON, default=list)


url = os.getenv("DATABASE_URL", "sqlite:///bookings.db")
engine = create_engine(url, **({"connect_args": {"check_same_thread": False},
                                **({"poolclass": StaticPool} if url == "sqlite://" else {})}
                               if url.startswith("sqlite") else {}))
Base.metadata.create_all(engine)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


class BookingError(ValueError):
    pass


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _busy(s: Session, provider_id: int, start: datetime, end: datetime) -> list[Booking]:
    q = select(Booking).where(Booking.provider_id == provider_id,
                              Booking.status == "confirmed")
    return [b for b in s.scalars(q) if _utc(b.start) < end and start < _utc(b.end)]


def slots(s: Session, provider: Provider, service: Service, day: date,
          now: datetime | None = None) -> list[datetime]:
    """Bookable start times (UTC) on `day` in the provider's local timezone."""
    now = now or datetime.now(UTC)
    if day.isoformat() in provider.blocked_dates:
        return []
    tz = ZoneInfo(provider.tz)
    windows = provider.hours.get(day.strftime("%a").lower(), [])
    need = timedelta(minutes=service.minutes + service.buffer_minutes)
    day_start = datetime.combine(day, time(0), tz).astimezone(UTC)
    busy = _busy(s, provider.id, day_start, day_start + timedelta(days=1, hours=2))
    out = []
    for a, b in windows:
        cur = datetime.combine(day, time.fromisoformat(a), tz).astimezone(UTC)
        stop = datetime.combine(day, time.fromisoformat(b), tz).astimezone(UTC)
        while cur + timedelta(minutes=service.minutes) <= stop:
            end = cur + need
            if cur > now + timedelta(hours=1) and not any(
                    _utc(x.start) < end and cur < _utc(x.end) for x in busy):
                out.append(cur)
            cur += SLOT_STEP
    return out


def book(s: Session, provider: Provider, service: Service, start: datetime, name: str,
         email: str, now: datetime | None = None) -> Booking:
    start = _utc(start)
    local_day = start.astimezone(ZoneInfo(provider.tz)).date()
    if start not in slots(s, provider, service, local_day, now):
        raise BookingError("that time is no longer available")
    end = start + timedelta(minutes=service.minutes + service.buffer_minutes)
    if _busy(s, provider.id, start, end):  # re-check inside the transaction
        raise BookingError("that time is no longer available")
    b = Booking(ref=secrets.token_hex(4).upper(), provider_id=provider.id, service_id=service.id,
                customer_name=name, customer_email=email.lower(), start=start, end=end)
    s.add(b)
    s.commit()
    return b


def cancel(s: Session, b: Booking, now: datetime | None = None, by_staff: bool = False) -> None:
    now = now or datetime.now(UTC)
    if b.status != "confirmed":
        raise BookingError(f"booking is {b.status}")
    if not by_staff and _utc(b.start) - now < CANCEL_WINDOW:
        raise BookingError("cancellations within 24 hours must be made by phone")
    b.status = "cancelled"
    s.commit()


def reschedule(s: Session, b: Booking, new_start: datetime, now: datetime | None = None
               ) -> Booking:
    provider, service = s.get(Provider, b.provider_id), s.get(Service, b.service_id)
    cancel(s, b, now)
    try:
        return book(s, provider, service, new_start, b.customer_name, b.customer_email, now)
    except BookingError:
        b.status = "confirmed"  # roll back: keep the original slot
        s.commit()
        raise


def due_reminders(s: Session, now: datetime | None = None) -> list[tuple[Booking, str]]:
    """Reminders due now; marks them sent so a cron run never double-sends."""
    now = now or datetime.now(UTC)
    out = []
    for b in s.scalars(select(Booking).where(Booking.status == "confirmed")):
        for lead in REMINDERS:
            label = f"{int(lead.total_seconds() // 3600)}h"
            if label not in b.reminders_sent and _utc(b.start) - lead <= now < _utc(b.start):
                b.reminders_sent = [*b.reminders_sent, label]
                out.append((b, label))
    s.commit()
    return out


def ics(b: Booking, service: Service, provider: Provider) -> str:
    f = "%Y%m%dT%H%M%SZ"
    end = _utc(b.start) + timedelta(minutes=service.minutes)
    return "\r\n".join([
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//bookly//EN", "METHOD:REQUEST",
        "BEGIN:VEVENT", f"UID:{b.ref}@bookly", f"DTSTAMP:{datetime.now(UTC):{f}}",
        f"DTSTART:{_utc(b.start):{f}}", f"DTEND:{end:{f}}",
        f"SUMMARY:{service.name} with {provider.name}",
        f"DESCRIPTION:Booking ref {b.ref}", "STATUS:CONFIRMED", "END:VEVENT",
        "END:VCALENDAR", ""])
