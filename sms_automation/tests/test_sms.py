import json
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import sms


class ScheduleTests(unittest.TestCase):
    def load_config(self, config: dict[str, object]) -> dict[str, object]:
        with tempfile.TemporaryDirectory() as directory:
            schedule_file = Path(directory) / "schedule.json"
            schedule_file.write_text(json.dumps(config), encoding="utf-8")
            with patch.object(sms, "SCHEDULE_FILE", schedule_file):
                return sms.load_schedule()

    def test_valid_weekly_schedule_loads(self) -> None:
        config = self.load_config(
            {
                "frequency": "weekly",
                "weekday": "monday",
                "time": "09:30",
                "message": "Hello",
            }
        )

        self.assertEqual(config["frequency"], "weekly")
        self.assertTrue(sms.is_scheduled_for(config, date(2026, 12, 28)))

    def test_rejects_invalid_eat_time(self) -> None:
        with self.assertRaisesRegex(ValueError, "24-hour HH:MM"):
            self.load_config(
                {
                    "frequency": "one_time",
                    "date": "2026-12-31",
                    "time": "24:00",
                    "message": "Hello",
                }
            )

    def test_one_time_date_must_match_today(self) -> None:
        config = self.load_config(
            {
                "frequency": "one_time",
                "date": "2026-12-31",
                "time": "09:30",
                "message": "Hello",
            }
        )

        self.assertTrue(sms.is_scheduled_for(config, date(2026, 12, 31)))
        self.assertFalse(sms.is_scheduled_for(config, date(2027, 1, 1)))

    def test_monthly_day_31_skips_shorter_months(self) -> None:
        config = self.load_config(
            {
                "frequency": "monthly",
                "day_of_month": 31,
                "time": "09:30",
                "message": "Hello",
            }
        )

        self.assertFalse(sms.is_scheduled_for(config, date(2027, 2, 28)))

    def test_scheduled_action_targets_next_eat_date(self) -> None:
        now = datetime(2026, 12, 31, 23, 0, tzinfo=timezone(timedelta(hours=3)))

        self.assertEqual(
            sms.get_target_date(now, "schedule"),
            date(2027, 1, 1),
        )
        self.assertEqual(sms.get_target_date(now, "workflow_dispatch"), now.date())

    @patch.dict(
        os.environ,
        {
            "CONTACTS_JSON": (
                '[{"Firstname":"Amina","Lastname":"Otieno","Phone":"+254712345678"},'
                '{"Phone":"+254722345678"}]'
            )
        },
    )
    def test_contacts_support_optional_names_and_required_phone(self) -> None:
        self.assertEqual(
            sms.load_contacts(),
            ["+254712345678", "+254722345678"],
        )

    @patch.dict(os.environ, {"CONTACTS_JSON": '[{"Firstname":"Amina"}]'})
    def test_contact_phone_is_required(self) -> None:
        with self.assertRaisesRegex(ValueError, "valid E.164 Phone"):
            sms.load_contacts()

    def test_api_body_uses_textsms_fields_and_eat_timestamp(self) -> None:
        scheduled_at = datetime(
            2026, 12, 31, 9, 30, tzinfo=timezone(timedelta(hours=3))
        )
        body = json.loads(
            sms.make_request_body(
                "+254712345678",
                "Hello",
                scheduled_at,
                "api-key",
                "partner",
                "SENDER",
            )
        )

        self.assertEqual(body["mobile"], "254712345678")
        self.assertEqual(body["timeToSend"], int(scheduled_at.timestamp()))
        self.assertEqual(body["partnerID"], "partner")
        self.assertEqual(body["shortcode"], "SENDER")

    @patch("sms.urlopen")
    def test_textsms_response_code_must_be_success(self, urlopen) -> None:
        urlopen.return_value.__enter__.return_value = BytesIO(
            b'{"responses":[{"respose-code":1006}]}'
        )
        scheduled_at = datetime(
            2026, 12, 31, 9, 30, tzinfo=timezone(timedelta(hours=3))
        )

        with self.assertRaisesRegex(ValueError, "response code 1006"):
            sms.send_scheduled_message(
                "+254712345678",
                "Hello",
                scheduled_at,
                "api-key",
                "partner",
                "SENDER",
            )


if __name__ == "__main__":
    unittest.main()
