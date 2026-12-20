"""CLI: `booking-system seed` (demo data) and `booking-system remind` (run from cron)."""
import argparse

from sqlalchemy import select

from .core import Provider, Service, SessionLocal, due_reminders

WEEK = {d: [["09:00", "12:30"], ["13:30", "17:00"]] for d in ("mon", "tue", "wed", "thu", "fri")}


def seed() -> None:
    with SessionLocal() as s:
        if not s.scalar(select(Provider)):
            s.add_all([Provider(name="Dr. Asha Mehta", tz="America/New_York", hours=WEEK,
                                blocked_dates=[]),
                       Provider(name="Dr. Liam Chen", tz="America/Los_Angeles",
                                hours={**WEEK, "sat": [["10:00", "14:00"]]}, blocked_dates=[]),
                       Service(name="New patient exam", minutes=60, buffer_minutes=15,
                               price_cents=15000),
                       Service(name="Cleaning", minutes=45, buffer_minutes=15, price_cents=9500),
                       Service(name="Consultation", minutes=30, buffer_minutes=0,
                               price_cents=0)])
            s.commit()
    print("seeded 2 providers, 3 services")


def main() -> None:
    ap = argparse.ArgumentParser(prog="booking-system")
    ap.add_argument("cmd", choices=["seed", "remind"])
    a = ap.parse_args()
    if a.cmd == "seed":
        seed()
    else:
        with SessionLocal() as s:
            for b, label in due_reminders(s):
                # plug in SMTP / Twilio here
                print(f"[{label}] reminder → {b.customer_email} for {b.start:%Y-%m-%d %H:%M} UTC")


if __name__ == "__main__":
    main()
