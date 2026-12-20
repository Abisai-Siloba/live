import argparse
import json
import os
import smtplib
import ssl
from datetime import datetime
from email.message import EmailMessage
from io import StringIO
from pathlib import Path
from zoneinfo import ZoneInfo
import pandas as pd
import requests

CONFIG_FILE = Path(__file__).parent / "market_config.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}


def load_config() -> dict:
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def is_scheduled_window(config: dict) -> bool:
    tz = ZoneInfo(config.get("timezone", "Africa/Nairobi"))
    now = datetime.now(tz)

    today_name = now.strftime("%A")
    if today_name not in config.get("send_days", []):
        print(f"Skipping: {today_name} is not in send_days.")
        return False

    hour, minute = map(int, config["send_time"].split(":"))
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    diff_minutes = (now - target).total_seconds() / 60

    if 0 <= diff_minutes < 15:
        return True

    print(f"Skipping: Current time ({now.strftime('%H:%M')}) does not match send_time ({config['send_time']}).")
    return False


def fetch_nse_html(watchlist: list[str], limit: int) -> str:
    url = "https://africanfinancials.com"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        tables = pd.read_html(StringIO(resp.text))
        df = pd.concat(tables, ignore_index=True)

        if watchlist:
            pattern = "|".join(watchlist)
            df = df[df["Company"].astype(str).str.contains(pattern, case=False, na=False)]
        else:
            df = df.head(limit)

        cols = [c for c in ["Company", "Price", "% Change", "Volume", "YTD %"] if c in df.columns]
        return df[cols].to_html(index=False, border=1, justify="left")
    except Exception as e:
        return f"<p><em>Could not fetch NSE data today: {e}</em></p>"


def fetch_mmf_html(watchlist: list[str], limit: int) -> str:
    url = "https://tafitifinance.co.ke"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        tables = pd.read_html(StringIO(resp.text))
        df = tables[0]

        if watchlist:
            pattern = "|".join(watchlist)
            name_col = df.columns[1] if len(df.columns) > 1 else df.columns[0]
            df = df[df[name_col].astype(str).str.contains(pattern, case=False, na=False)]
        else:
            df = df.head(limit)

        return df.iloc[:, :5].to_html(index=False, border=1, justify="left")
    except Exception as e:
        return f"<p><em>Could not fetch MMF data today: {e}</em></p>"


def send_email(html_body: str, config: dict) -> None:
    sender = os.environ["EMAIL_SENDER"]
    password = os.environ["EMAIL_APP_PASSWORD"]
    recipients = config.get("recipients") or [os.environ.get("EMAIL_RECEIVER", sender)]

    tz = ZoneInfo(config.get("timezone", "Africa/Nairobi"))
    today = datetime.now(tz).strftime("%d %b %Y")
    subject_prefix = config.get("email_subject", "Daily NSE & MMF Market Update")

    msg = EmailMessage()
    msg["Subject"] = f"{subject_prefix} — {today}"
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg.set_content("View this email in an HTML-compatible client to see today's market tables.")
    msg.add_alternative(html_body, subtype="html")

    context = ssl.create_default_context()
    with smtplib.SMTP_SSL("https://gmail.com", 465, context=context) as server:
        server.login(sender, password)
        server.send_message(msg)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scheduled", action="store_true", help="Check schedule window before sending")
    args = parser.parse_args()

    config = load_config()

    if args.scheduled and not is_scheduled_window(config):
        return

    sections = []
    limit = config.get("max_rows_if_empty", 10)

    if config.get("include_nse", True):
        nse_table = fetch_nse_html(config.get("nse_watchlist", []), limit)
        sections.append(f"<h3>NSE Watchlist</h3>{nse_table}")

    if config.get("include_mmf", True):
        mmf_table = fetch_mmf_html(config.get("mmf_watchlist", []), limit)
        sections.append(f"<h3>Kenyan Money Market Funds</h3>{mmf_table}")

    if not sections:
        print("Skipping: Both include_nse and include_mmf are set to false.")
        return

    email_html = f"""
    <html>
      <body style="font-family: Arial, sans-serif; color: #222;">
        <h2>{config.get("email_subject", "Daily NSE & MMF Market Update")}</h2>
        {"<br>".join(sections)}
      </body>
    </html>
    """
    send_email(email_html, config)
    print("Market update email sent successfully.")



if __name__ == "__main__":
    main()
