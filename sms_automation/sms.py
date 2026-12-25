"""Schedule opted-in contacts' messages through the TextSMS API."""

import json
import os
import re
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


BASE_DIR = Path(__file__).resolve().parent
SCHEDULE_FILE = BASE_DIR / "schedule.json"
EAT = timezone(timedelta(hours=3), name="EAT")
E164_PATTERN = re.compile(r"^\+[1-9]\d{7,14}$")
TIME_PATTERN = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SEND_ENDPOINT = "https://sms.textsms.co.ke/api/services/sendsms/"


def load_schedule() -> dict[str, Any]:
    try:
        config = json.loads(SCHEDULE_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError("schedule.json must contain valid JSON.") from exc
    if not isinstance(config, dict):
        raise ValueError("schedule.json must contain a JSON object.")

    frequency = config.get("frequency")
    if not isinstance(frequency, str) or frequency not in {
        "one_time",
        "weekly",
        "monthly",
    }:
        raise ValueError("frequency must be one_time, weekly, or monthly.")

    message = config.get("message")
    if not isinstance(message, str) or not message.strip():
        raise ValueError("message in schedule.json must not be empty.")
    if message.strip().startswith("REPLACE:"):
        raise ValueError("Replace the message placeholder in schedule.json before sending.")

    scheduled_time = config.get("time")
    if not isinstance(scheduled_time, str) or not TIME_PATTERN.fullmatch(scheduled_time):
        raise ValueError("time must be a 24-hour HH:MM value in EAT.")

    if frequency == "one_time":
        scheduled_date = config.get("date")
        if not isinstance(scheduled_date, str) or not DATE_PATTERN.fullmatch(
            scheduled_date
        ):
            raise ValueError("date must be YYYY-MM-DD when frequency is one_time.")
        try:
            date.fromisoformat(scheduled_date)
        except ValueError as exc:
            raise ValueError("date must be YYYY-MM-DD when frequency is one_time.") from exc
    elif frequency == "weekly":
        weekday = config.get("weekday")
        if not isinstance(weekday, str) or weekday.lower() not in {
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
            "sunday",
        }:
            raise ValueError(
                "weekday must be a weekday name when frequency is weekly."
            )
    else:
        day_of_month = config.get("day_of_month")
        if (
            not isinstance(day_of_month, int)
            or isinstance(day_of_month, bool)
            or not 1 <= day_of_month <= 31
        ):
            raise ValueError(
                "day_of_month must be between 1 and 31 when frequency is monthly."
            )

    return config


def load_contacts() -> list[str]:
    raw_contacts = os.getenv("CONTACTS_JSON")
    if not raw_contacts:
        raise ValueError("Configure CONTACTS_JSON as a JSON array of contacts.")
    try:
        contacts = json.loads(raw_contacts)
    except json.JSONDecodeError as exc:
        raise ValueError("CONTACTS_JSON must be a valid JSON array.") from exc
    if not isinstance(contacts, list) or not contacts:
        raise ValueError("CONTACTS_JSON must be a non-empty JSON array.")

    phones: list[str] = []
    seen: set[str] = set()
    for index, contact in enumerate(contacts, start=1):
        if not isinstance(contact, dict):
            raise ValueError(
                f"CONTACTS_JSON entry {index} must be an object with a Phone field."
            )
        for name_field in ("Firstname", "Lastname"):
            name = contact.get(name_field)
            if name is not None and not isinstance(name, str):
                raise ValueError(
                    f"CONTACTS_JSON entry {index} has an invalid {name_field} field."
                )

        phone = contact.get("Phone")
        if not isinstance(phone, str) or not E164_PATTERN.fullmatch(phone):
            raise ValueError(
                f"CONTACTS_JSON entry {index} must have a valid E.164 Phone, "
                "such as +254712345678."
            )
        if phone in seen:
            raise ValueError(f"CONTACTS_JSON contains duplicate phone at entry {index}.")
        seen.add(phone)
        phones.append(phone)
    return phones


def is_scheduled_for(config: dict[str, Any], today: date) -> bool:
    frequency = config["frequency"]
    if frequency == "one_time":
        return config["date"] == today.isoformat()
    if frequency == "weekly":
        return config["weekday"].lower() == today.strftime("%A").lower()
    return config["day_of_month"] == today.day


def get_target_date(now: datetime, event_name: str) -> date:
    if event_name == "schedule":
        return now.date() + timedelta(days=1)
    return now.date()


def make_request_body(
    phone: str,
    message: str,
    scheduled_at: datetime,
    api_key: str,
    partner_id: str,
    shortcode: str,
) -> bytes:
    payload = {
        "apikey": api_key,
        "partnerID": partner_id,
        "mobile": phone[1:],
        "message": message,
        "shortcode": shortcode,
        "pass_type": "plain",
        "timeToSend": int(scheduled_at.timestamp()),
    }
    return json.dumps(payload).encode("utf-8")


def send_scheduled_message(
    phone: str,
    message: str,
    scheduled_at: datetime,
    api_key: str,
    partner_id: str,
    shortcode: str,
) -> None:
    request = Request(
        SEND_ENDPOINT,
        data=make_request_body(
            phone, message, scheduled_at, api_key, partner_id, shortcode
        ),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=30) as response:
        body = response.read()

    try:
        result = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ValueError("TextSMS returned an invalid JSON response.") from exc

    responses = result.get("responses") if isinstance(result, dict) else None
    if not isinstance(responses, list) or len(responses) != 1:
        raise ValueError("TextSMS returned an unexpected response.")
    item = responses[0]
    if not isinstance(item, dict):
        raise ValueError("TextSMS returned an unexpected response.")
    status_code = item.get("respose-code", item.get("response-code"))
    if str(status_code) != "200":
        raise ValueError(f"TextSMS rejected the message (response code {status_code}).")


def main() -> int:
    try:
        config = load_schedule()
        contacts = load_contacts()
        credentials = {
            "TEXTSMS_API_KEY": os.getenv("TEXTSMS_API_KEY"),
            "TEXTSMS_PARTNER_ID": os.getenv("TEXTSMS_PARTNER_ID"),
            "TEXTSMS_SHORTCODE": os.getenv("TEXTSMS_SHORTCODE"),
        }
        missing_credentials = [name for name, value in credentials.items() if not value]
        if missing_credentials:
            raise ValueError(
                "Configure the required GitHub secrets: "
                + ", ".join(missing_credentials)
                + "."
            )
    except (OSError, ValueError) as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    now = datetime.now(EAT)
    target_date = get_target_date(now, os.getenv("GITHUB_EVENT_NAME", ""))
    if not is_scheduled_for(config, target_date):
        print(f"No messages are scheduled for {target_date.isoformat()} EAT.")
        return 0

    hour, minute = map(int, config["time"].split(":"))
    scheduled_at = datetime.combine(target_date, time(hour, minute), tzinfo=EAT)
    if scheduled_at <= now:
        print(
            "The configured EAT send time has passed. No messages were scheduled.",
            file=sys.stderr,
        )
        return 2

    api_key = os.environ["TEXTSMS_API_KEY"]
    partner_id = os.environ["TEXTSMS_PARTNER_ID"]
    shortcode = os.environ["TEXTSMS_SHORTCODE"]
    failures = 0
    for index, phone in enumerate(contacts, start=1):
        try:
            send_scheduled_message(
                phone, config["message"], scheduled_at, api_key, partner_id, shortcode
            )
            print(f"Scheduled {index}/{len(contacts)} for {scheduled_at:%Y-%m-%d %H:%M} EAT.")
        except (HTTPError, URLError, TimeoutError, ValueError) as exc:
            failures += 1
            print(
                f"Failed to schedule message {index}/{len(contacts)}: {exc}",
                file=sys.stderr,
            )

    if failures:
        print(f"Finished with {failures} failed message(s).", file=sys.stderr)
        return 1
    print(f"Successfully scheduled {len(contacts)} message(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
