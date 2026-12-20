"""Public booking API + booking page."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from .core import (
    Booking,
    BookingError,
    Provider,
    Service,
    SessionLocal,
    book,
    cancel,
    ics,
    reschedule,
    slots,
)

app = FastAPI(title="Bookly", version="1.0.0")


def db():
    with SessionLocal() as s:
        yield s


DB = Annotated[Session, Depends(db)]


class BookIn(BaseModel):
    provider_id: int
    service_id: int
    start: datetime
    name: str
    email: EmailStr


class RescheduleIn(BaseModel):
    start: datetime


def _get(s: Session, model, id_: int):
    if not (obj := s.get(model, id_)):
        raise HTTPException(404, f"{model.__name__.lower()} not found")
    return obj


def _by_ref(s: Session, ref: str) -> Booking:
    b = s.scalar(select(Booking).where(Booking.ref == ref.upper()))
    if not b:
        raise HTTPException(404, "booking not found")
    return b


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/catalog")
def catalog(s: DB) -> dict:
    return {"providers": [{"id": p.id, "name": p.name, "tz": p.tz}
                          for p in s.scalars(select(Provider))],
            "services": [{"id": x.id, "name": x.name, "minutes": x.minutes,
                          "price_cents": x.price_cents} for x in s.scalars(select(Service))]}


@app.get("/availability")
def availability(provider_id: int, service_id: int, day: date, s: DB) -> dict:
    p, sv = _get(s, Provider, provider_id), _get(s, Service, service_id)
    tz = ZoneInfo(p.tz)
    return {"tz": p.tz, "slots": [{"start": t.isoformat(),
                                   "local": t.astimezone(tz).strftime("%H:%M")}
                                  for t in slots(s, p, sv, day)]}


@app.post("/bookings", status_code=201)
def create(body: BookIn, s: DB) -> dict:
    p, sv = _get(s, Provider, body.provider_id), _get(s, Service, body.service_id)
    try:
        b = book(s, p, sv, body.start, body.name, body.email)
    except BookingError as e:
        raise HTTPException(409, str(e)) from None
    return {"ref": b.ref, "start": b.start.isoformat(), "status": b.status}


@app.delete("/bookings/{ref}")
def cancel_booking(ref: str, s: DB) -> dict:
    b = _by_ref(s, ref)
    try:
        cancel(s, b)
    except BookingError as e:
        raise HTTPException(409, str(e)) from None
    return {"ref": b.ref, "status": b.status}


@app.post("/bookings/{ref}/reschedule")
def move(ref: str, body: RescheduleIn, s: DB) -> dict:
    try:
        nb = reschedule(s, _by_ref(s, ref), body.start)
    except BookingError as e:
        raise HTTPException(409, str(e)) from None
    return {"ref": nb.ref, "start": nb.start.isoformat()}


@app.get("/bookings/{ref}.ics")
def calendar(ref: str, s: DB) -> Response:
    b = _by_ref(s, ref)
    return Response(ics(b, s.get(Service, b.service_id), s.get(Provider, b.provider_id)),
                    media_type="text/calendar")


@app.get("/", response_class=HTMLResponse)
def page() -> str:
    return (Path(__file__).parent / "book.html").read_text()
