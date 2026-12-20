import os
from datetime import UTC, date, datetime, timedelta

os.environ["DATABASE_URL"] = "sqlite://"

import pytest
from fastapi.testclient import TestClient

from bookly.api import app
from bookly.cli import seed
from bookly.core import (
    BookingError,
    Provider,
    Service,
    SessionLocal,
    book,
    cancel,
    due_reminders,
    ics,
    reschedule,
    slots,
)

seed()
MON = date(2027, 3, 15)  # a Monday; New York is on EDT (UTC-4) from 14 Mar 2027
NOW = datetime(2027, 3, 1, tzinfo=UTC)


@pytest.fixture
def s():
    with SessionLocal() as sess:
        yield sess


def ny(h, m=0, day=MON):
    from zoneinfo import ZoneInfo
    return datetime(day.year, day.month, day.day, h, m, tzinfo=ZoneInfo("America/New_York")
                    ).astimezone(UTC)


def test_slots_respect_hours_breaks_and_dst(s):
    p, exam = s.get(Provider, 1), s.get(Service, 1)  # 60 min + 15 buffer
    sl = slots(s, p, exam, MON, NOW)
    assert sl[0] == ny(9) and sl[0].hour == 13  # 09:00 EDT = 13:00 UTC after DST change
    assert ny(11, 30) in sl and ny(11, 45) not in sl  # must end by 12:30 lunch break
    assert ny(13, 30) in sl and sl[-1] == ny(16)
    assert slots(s, p, exam, date(2027, 3, 13), NOW) == []  # Saturday closed


def test_booking_blocks_overlaps_including_buffer(s):
    p, exam, consult = s.get(Provider, 1), s.get(Service, 1), s.get(Service, 3)
    day = date(2027, 3, 16)
    b = book(s, p, exam, ny(10, day=day), "Ana", "ANA@x.com", NOW)
    assert b.end - b.start == timedelta(minutes=75)
    with pytest.raises(BookingError):
        book(s, p, consult, ny(10, 30, day), "Ben", "b@x.com", NOW)
    with pytest.raises(BookingError):  # 11:00 sits in the 15-min buffer
        book(s, p, consult, ny(11, 0, day), "Ben", "b@x.com", NOW)
    assert book(s, p, consult, ny(11, 15, day), "Ben", "b@x.com", NOW)
    assert ny(10, day=day) not in slots(s, p, exam, day, NOW)


def test_cancellation_policy_and_reschedule(s):
    p, sv = s.get(Provider, 1), s.get(Service, 2)
    day = date(2027, 3, 17)
    b = book(s, p, sv, ny(9, day=day), "Cy", "c@x.com", NOW)
    with pytest.raises(BookingError, match="24 hours"):
        cancel(s, b, now=ny(9, day=day) - timedelta(hours=3))
    nb = reschedule(s, b, ny(14, day=day), NOW)
    assert b.status == "cancelled" and nb.status == "confirmed"
    other = book(s, p, sv, ny(15, day=day), "Di", "d@x.com", NOW)
    with pytest.raises(BookingError):  # target slot taken → original kept
        reschedule(s, nb, ny(15, day=day), NOW)
    assert nb.status == "confirmed" and other.status == "confirmed"


def test_reminders_fire_once(s):
    p, sv = s.get(Provider, 2), s.get(Service, 3)
    day = date(2027, 3, 18)
    b = book(s, p, sv, datetime(2027, 3, 18, 17, tzinfo=UTC), "Ed", "e@x.com", NOW)
    at = b.start - timedelta(hours=23)
    mine = lambda when: [lbl for x, lbl in due_reminders(s, when) if x.ref == b.ref]  # noqa: E731
    assert mine(at) == ["24h"]
    assert mine(at) == []  # never double-sent
    assert mine(b.start - timedelta(hours=1)) == ["2h"]
    assert "DTSTART:20270318T170000Z" in ics(b, sv, p) and day


def test_api_flow():
    c = TestClient(app)
    day = (datetime.now(UTC) + timedelta(days=9)).date()
    while day.weekday() > 4:
        day += timedelta(days=1)
    av = c.get("/availability", params={"provider_id": 1, "service_id": 3, "day": day}).json()
    first = av["slots"][0]["start"]
    payload = {"provider_id": 1, "service_id": 3, "start": first, "name": "Fi",
               "email": "f@x.com"}
    r = c.post("/bookings", json=payload)
    assert r.status_code == 201
    assert c.post("/bookings", json=payload).status_code == 409
    ref = r.json()["ref"]
    assert c.get(f"/bookings/{ref}.ics").text.startswith("BEGIN:VCALENDAR")
    assert c.delete(f"/bookings/{ref}").json()["status"] == "cancelled"
    assert c.get("/availability", params={"provider_id": 9, "service_id": 3, "day": day}
                 ).status_code == 404
