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

# Maps company names in stocks_config.json to NSE tickers
WATCHLIST_ALIASES = {
    "safaricom": "scom|safaricom",
    "equity": "eqty|equity",
    "kcb": "kcb",
    "co-op": "coop|co-op",
    "coop": "coop|co-op",
    "eabl": "eabl|east african breweries",
    "absa": "absa",
    "ncba": "ncba",
    "stanbic": "sbic|stanbic",
    "stanchart": "scbk|standard chartered",
    "britam": "brit|britam",
    "cic": "cic",
    "sanlam": "slam|sanlam",
    "kenya re": "knre|kenya re",
    "kplc": "kplc|kenya power",
    "kengen": "kegn|kengen",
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
    primary_url = "https://live.mystocks.co.ke/m/pricelist"
    backup_url = "https://www.nse.co.ke/market-statistics/"

    # 1. Primary: myStocks full NSE pricelist
    try:
        logging.info("Fetching NSE data from %s", primary_url)
        resp = requests.get(primary_url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        tables = pd.read_html(StringIO(resp.text))
        df = pd.concat(tables, ignore_index=True)

        name_col = df.columns[0]
        price_col = df.columns[1]
        df = df[df[name_col].notna() & (df[name_col].astype(str) != df[price_col].astype(str))]
        df = df.rename(columns={name_col: "Ticker"})

        if watchlist:
            pattern = build_pattern(watchlist)
            df = df[df["Ticker"].astype(str).str.contains(pattern, case=False, na=False)]
        else:
            df = df.head(limit)

        cols = [c for c in ["Ticker", "Price", "Change", "Volume"] if c in df.columns]
        logging.info("Fetched %d NSE rows from primary source.", len(df))
        return style_html_table(df[cols].fillna("-")), None
    except Exception as primary_err:
        logging.warning("Primary NSE source failed (%s). Trying backup...", primary_err)

    # 2. Backup: Official NSE Market Statistics page
    try:
        logging.info("Fetching NSE data from backup %s", backup_url)
        resp = requests.get(backup_url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        tables = pd.read_html(StringIO(resp.text))
        df = next((t for t in tables if "Company" in t.columns and "Last Traded Price" in t.columns), tables[0])

        if watchlist:
            pattern = build_pattern(watchlist)
            df = df[df["Company"].astype(str).str.contains(pattern, case=False, na=False)]
        else:
            df = df.head(limit)

        cols = [c for c in ["Company", "Last Traded Price", "Change (%)", "Volume"] if c in df.columns]
        logging.info("Fetched %d NSE rows from backup source.", len(df))
        return style_html_table(df[cols].fillna("-")), None
    except Exception as backup_err:
        err_msg = f"NSE fetch error (both sources failed): {backup_err}"
        logging.error(err_msg)
        return f"<p><em>Could not fetch NSE data today: {backup_err}</em></p>", err_msg


def fetch_mmf_html(watchlist: list[str], limit: int) -> tuple[str, str | None]:
    url = "https://pesacalc.co.ke/best-money-market-funds-kenya"
    try:
        logging.info("Fetching MMF data from %s", url)
        resp = requests.get(url, headers=HEADERS, timeout=20)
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
    with smtplib.SMTP_SSL("https://gmail.com", 465, context=context) as server:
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
            sections.append(f"<h3 style='color: #111827;'>MMF Watchlist</h3>{mmf_table}")
            if mmf_err:
                fetch_errors.append(mmf_err)

        html_body = "".join(sections)
        send_market_email(html_body, config)

        if fetch_errors:
            logging.warning("Completed with fetch errors: %s", "; ".join(fetch_errors))

    except Exception as error:
        error_summary = traceback.format_exc()
        logging.error("Market update script failed: %s", error_summary)
        send_error_email(error_summary, config)
    finally:
        logging.info("Market update execution finished.")


if __name__ == "__main__":
    main()
