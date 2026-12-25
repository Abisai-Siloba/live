# TextSMS automation

This workflow submits opted-in SMS messages to the TextSMS Kenya API. The
message, frequency, and send time are editable in `schedule.json`; recipients
and TextSMS credentials are supplied as GitHub Actions secrets.

## Configure

1. Edit `schedule.json`. `time` is 24-hour `HH:MM` in East Africa Time
   (`Africa/Nairobi`, UTC+3 year-round). Choose one of:

   ```json
   {
     "frequency": "one_time",
     "date": "2027-01-31",
     "time": "09:00",
     "message": "Your message"
   }
   ```

   ```json
   {
     "frequency": "weekly",
     "weekday": "monday",
     "time": "09:00",
     "message": "Your message"
   }
   ```

   ```json
   {
     "frequency": "monthly",
     "day_of_month": 15,
     "time": "09:00",
     "message": "Your message"
   }
   ```

   A monthly day that does not exist in a month (for example, the 31st in
   February) is skipped for that month.
2. Add these repository Actions secrets:
   - `CONTACTS_JSON`: a JSON array of contacts. Each contact has optional
     `Firstname` and `Lastname` fields and a required E.164 `Phone` field:

     ```json
     [
       {
         "Firstname": "Amina",
         "Lastname": "Otieno",
         "Phone": "+254712345678"
       },
       {
         "Phone": "+254722345678"
       }
     ]
     ```
   - `TEXTSMS_API_KEY`: the API key from the TextSMS account.
   - `TEXTSMS_PARTNER_ID`: the TextSMS partner ID.
   - `TEXTSMS_SHORTCODE`: the registered sender ID/shortcode.
3. Enable Actions and keep the workflow file on the repository's default branch.
   The scheduled workflow runs daily at 23:00 EAT and checks the next EAT date,
   then asks TextSMS to deliver at the configured time. Running the scheduler
   the evening before also supports a configured time of 00:00. You can run it
   manually; a manual run checks the current EAT date and submits only when the
   configured time is still in the future.

Contacts must have unique E.164 `Phone` values. `Firstname` and `Lastname` may
be omitted or empty; the sender converts `Phone` to a digits-only international
number for TextSMS. The script does not log contact numbers, message contents,
or credentials. Do not rerun a successful workflow run for the same scheduled
date or manually dispatch it after that date has already been submitted:
TextSMS may accept the repeated request as a second scheduled SMS.

TextSMS API reference: [Bulk SMS API](https://textsms.co.ke/bulk-sms-api/).
