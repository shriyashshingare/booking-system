# Booking System

Online appointment booking for clinics, salons and home-service businesses. Customers choose a service, provider and time, then get a reference and a calendar invite. Owners get correct availability across timezones and DST, with no double bookings.

## Features
- **Availability engine:** weekly hours with breaks (e.g. 09:00–12:30 and 13:30–17:00), blocked dates, 15-minute slot grid, a 1-hour minimum lead time, and service duration **plus buffer** for clean-up or travel.
- **Timezone-correct:** providers work in local time (`zoneinfo`) and everything is stored in UTC. Tested across the US DST switch.
- **Conflict-safe booking:** overlap checks include buffers and are repeated at write time. A taken slot returns 409.
- **Policies:** self-service cancellation only more than 24 h ahead. Rescheduling is atomic: if the new slot fails, the original booking is kept.
- **Reminders:** 24 h and 2 h before, idempotent, so a cron run never double-sends (`booking-system remind`). Plug in SMTP or Twilio.
- **Calendar invites:** `.ics` (RFC 5545) for Google, Apple and Outlook.
- A mobile-friendly booking page at `/`.

## Quick start
```bash
pip install -e ".[dev]"
booking-system seed
uvicorn bookly.api:app --reload            # http://localhost:8000
# */15 * * * *  booking-system remind      (cron)
```

## API
`GET /catalog` · `GET /availability?provider_id=&service_id=&day=` · `POST /bookings` · `DELETE /bookings/{ref}` · `POST /bookings/{ref}/reschedule` · `GET /bookings/{ref}.ics`

## Tests
`pytest -q` runs 5 tests: slot generation around breaks and **the DST change** (09:00 EDT = 13:00 UTC), overlap and buffer conflicts, the 24-hour cancellation rule, safe rescheduling rollback, once-only reminders, ICS output and the HTTP flow.
