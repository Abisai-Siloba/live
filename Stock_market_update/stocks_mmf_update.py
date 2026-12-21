import argparse
import json
import logging
import os
import smtplib
import ssl
import sys
import traceback
from datetime import datetime
from email.message import EmailMessage
from io import StringIO
from pathlib import Path
from zoneinfo import ZoneInfo
import pandas as pd
import requests

BASE_DIR = Path(__file__).parent
CONFIG_FILE = BASE_DIR / "stocks_config.json"
LOG_FILE = BASE_DIR / "market_update.log"
SMTP_HOST = ".".join(["smtp", "gmail", "com"])
SMTP_PORT = 465

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}

WATCHLIST_ALIASES = {
    "safaricom": "safaricom|scom",
    "equity": "equity|eqty",
    "kcb": "kcb",
    "co-op": "co-op|co-operative|coop",
    "coop": "co-op|co-operative|coop",
    "eabl": "eabl|east african breweries",
    "absa": "absa",
    "ncba": "ncba",
    "stanbic": "stanbic|sbic",
    "stanchart": "standard chartered|scbk",
    "britam": "britam|brit",
    "cic": "cic",
    "sanlam": "sanlam|slam",
    "kenya re": "kenya re|knre",
    "kplc": "kenya power|kplc",
    "kengen": "kengen|kegn",
    "bat": "bat",
}


def build_pattern(watchlist: list[str]) -> str:
    expanded = []
    for item in watchlist:
        key = item.strip().lower()
        expanded.append(WATCHLIST_ALIASES.get(key, item.strip()))
    return "|".join(expanded)


def load_config() -> dict:
    logging.info("Loading configuration from %s", CONFIG_FILE)
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def is_scheduled_window(config: dict) -> bool:
    tz = ZoneInfo(config.get("timezone", "Africa/Nairobi"))
    now = datetime.now(tz)

    today_name = now.strftime("%A")
    if today_name not in config.get("send_days", []):
        logging.info("Skipping: %s is not in send_days.", today_name)
        return False

    hour, minute = map(int, config["send_time"].split(":"))
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    diff_minutes = (now - target).total_seconds() / 60

    if 0 <= diff_minutes < 15:
        return True

    logging.info(
        "Skipping: Current time (%s) does not match send_time (%s).",
        now.strftime("%H:%M"),
        config["send_time"],
    )
    return False


def style_html_table(df: pd.DataFrame) -> str:
    if df.empty:
        return "<p><em>No matching entries found for your watchlist today.</em></p>"

    raw_html = df.to_html(index=False, border=0, justify="left")
    return (
        raw_html.replace(
            '<table class="dataframe">',
            '<table style="border-collapse: collapse; width: 100%; max-width: 720px; font-size: 14px;">',
        )
        .replace(
            "<th>",
            '<th style="background-color: #1f2937; color: #ffffff; text-align: left; padding: 8px 10px; border: 1px solid #d1d5db;">',
        )
        .replace(
            "<td>",
            '<td style="padding: 8px 10px; border: 1px solid #d1d5db;">',
        )
    )


def fetch_nse_html(watchlist: list[str], limit: int) -> tuple[str, str | None]:
    url = "https://www.nse.co.ke/market-statistics/"
    try:
        logging.info("Fetching NSE data from %s", url)
        resp = requests.get(url, headers=HEADERS, timeout=25)
        resp.raise_for_status()
        tables = pd.read_html(StringIO(resp.text))

        equity_tables = []
        for t in tables:
            t.columns = [str(c).strip() for c in t.columns]
            if any(c.lower() == "company" for c in t.columns):
                equity_tables.append(t)

        if not equity_tables:
            raise ValueError(f"Could not locate Company price table among {len(tables)} tables.")

        df = pd.concat(equity_tables, ignore_index=True)
        company_col = next(c for c in df.columns if c.lower() == "company")

        if watchlist:
            pattern = build_pattern(watchlist)
            df = df[df[company_col].astype(str).str.contains(pattern, case=False, na=False)]
        else:
            df = df.head(limit)

        preferred = [company_col, "Last Traded Price", "Change (%)", "Volume"]
        cols = [c for c in preferred if c in df.columns] or list(df.columns[:4])
        logging.info("Fetched %d NSE rows.", len(df))
        return style_html_table(df[cols].fillna("-")), None
    except Exception as e:
        err_msg = f"NSE fetch error: {e}"
        logging.error(err_msg)
        return f"<p><em>Could not fetch NSE data today: {e}</em></p>", err_msg


def fetch_mmf_html(watchlist: list[str], limit: int) -> tuple[str, str | None]:
    url = "https://pesacalc.co.ke"
    try:
        logging.info("Fetching MMF data from %s", url)
        resp = requests.get(url, headers=HEADERS, timeout=25)
        resp.raise_for_status()
        tables = pd.read_html(StringIO(resp.text))

        mmf_tables = [t for t in tables if "Fund" in t.columns]
        df = pd.concat(mmf_tables, ignore_index=True) if mmf_tables else tables[0]

        if watchlist:
            pattern = "|".join(watchlist)
            mask = df["Fund"].astype(str).str.contains(pattern, case=False, na=False)
            if "Manager" in df.columns:
                mask = mask | df["Manager"].astype(str).str.contains(pattern, case=False, na=False)
            df = df[mask]
        else:
            df = df.head(limit)

        cols = [
            c for c in ["Fund", "Manager", "Gross yield", "Net (after 15% WHT)", "Minimum"]
            if c in df.columns
        ]
        logging.info("Fetched %d MMF rows.", len(df))
        return style_html_table(df[cols].fillna("-")), None
    except Exception as e:
        err_msg = f"MMF fetch error: {e}"
        logging.error(err_msg)
        return f"<p><em>Could not fetch MMF data today: {e}</em></p>", err_msg


def send_smtp_message(msg: EmailMessage) -> None:
    sender = os.environ["EMAIL_SENDER"]
    password = os.environ["EMAIL_APP_PASSWORD"]
    context = ssl.create_default_context()
    with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=context) as server:
        server.login(sender, password)
        server.send_message(msg)


def send_market_email(html_body: str, config: dict) -> None:
    sender = os.environ["EMAIL_SENDER"]
    recipients = config.get("recipients") or [sender]

    tz = ZoneInfo(config.get("timezone", "Africa/Nairobi"))
    today = datetime.now(tz).strftime("%d %b %Y")
    subject_prefix = config.get("email_subject", "Daily NSE & MMF Market Update")

    msg = EmailMessage()
    msg["Subject"] = f"{subject_prefix} — {today}"
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg.set_content("View this email in an HTML-compatible client to see today's market tables.")
    msg.add_alternative(html_body, subtype="html")

    send_smtp_message(msg)
    logging.info("Market update email sent to %s", ", ".join(recipients))


def send_error_email(error_summary: str, config: dict | None = None) -> None:
    sender = os.environ.get("EMAIL_SENDER")
    password = os.environ.get("EMAIL_APP_PASSWORD")
    if not sender or not password:
        logging.error("Cannot send error email: EMAIL_SENDER or EMAIL_APP_PASSWORD missing.")
        return

    alert_to = (config or {}).get("error_alert_email") or sender
    log_contents = LOG_FILE.read_text(encoding="utf-8") if LOG_FILE.exists() else "No log file generated."

    msg = EmailMessage()
    msg["Subject"] = "ALERT: NSE & MMF Market Script Failed"
    msg["From"] = sender
    msg["To"] = alert_to
    msg.set_content(
        f"The market update script encountered an error:\n\n"
        f"{error_summary}\n\n"
        f"--- FULL EXECUTION LOG ---\n"
        f"{log_contents}"
    )

    try:
        send_smtp_message(msg)
        logging.info("Failure alert email sent to %s", alert_to)
    except Exception as smtp_err:
        logging.error("Failed to send error alert email: %s", smtp_err)


def main() -> None:
    config = None
    try:
        parser = argparse.ArgumentParser()
        parser.add_argument("--scheduled", action="store_true", help="Check schedule window before sending")
        args = parser.parse_args()

        config = load_config()

        if args.scheduled and not is_scheduled_window(config):
            return

        sections = []
        fetch_errors = []
        limit = config.get("max_rows_if_empty", 10)

        if config.get("include_nse", True):
            nse_table, nse_err = fetch_nse_html(config.get("nse_watchlist", []), limit)
            sections.append(f"<h3 style='color: #111827;'>NSE Watchlist</h3>{nse_table}")
            if nse_err:
                fetch_errors.append(nse_err)

        if config.get("include_mmf", True):
            mmf_table, mmf_err = fetch_mmf_html(config.get("mmf_watchlist", []), limit)
            sections.append(f"<h3 style='color: #111827;'>Kenyan Money Market Funds</h3>{mmf_table}")
            if mmf_err:
                fetch_errors.append(mmf_err)

        if not sections:
            logging.info("Skipping: Both include_nse and include_mmf are set to false.")
            return

        tz = ZoneInfo(config.get("timezone", "Africa/Nairobi"))
        timestamp = datetime.now(tz).strftime("%d %b %Y, %I:%M %p EAT")
        subject_heading = config.get("email_subject", "Daily NSE & MMF Market Update")

        email_html = f"""
        <html>
          <body style="font-family: Arial, sans-serif; color: #1f2937; line-height: 1.5;">
            <h2 style="margin-bottom: 4px;">{subject_heading}</h2>
            <p style="color: #6b7280; font-size: 13px; margin-top: 0;">Generated on {timestamp}</p>
            {"<br>".join(sections)}
          </body>
        </html>
        """
        send_market_email(email_html, config)

        if fetch_errors:
            send_error_email("\n".join(fetch_errors), config)

    except Exception:
        tb = traceback.format_exc()
        logging.critical("Unhandled exception:\n%s", tb)
        send_error_email(tb, config)
        sys.exit(1)


if __name__ == "__main__":
    main()
