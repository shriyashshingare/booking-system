# Case Study — Booking System

**Upwork job type:** Booking/scheduling web app / appointment system / Calendly-style build
**Typical brief:** "We need online booking for our dental practice (or salon, cleaning company): services with different lengths, staff schedules, reminders, no double bookings."

## Problem
Off-the-shelf schedulers don't fit custom rules like buffers between appointments, split shifts or cancellation policies, and home-grown ones break at the daylight-saving change or double-book under load.

## Solution
A booking engine plus booking page. It computes availability from working hours, breaks, blocked dates, existing bookings and per-service buffers, then enforces business policies on cancellations and reschedules and sends reminders and calendar invites.

## Engineering highlights
- **Time done properly:** local-time schedules, UTC storage, tested across a DST boundary.
- **Integrity:** overlap detection includes buffers and is re-checked at commit. Rescheduling rolls back to the original slot on failure.
- **Idempotent jobs:** reminder sends are recorded per booking, so overlapping cron runs are safe.

## Demo results
- 2 providers in different timezones, 3 services, and 5 automated tests including the March DST switch, buffer conflicts and a rescheduling rollback.

## Stack
Python, FastAPI, SQLAlchemy 2.0, zoneinfo, iCalendar (ICS), vanilla JS booking page, Docker, GitHub Actions
