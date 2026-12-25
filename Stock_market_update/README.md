# Daily NSE & Kenyan MMF Email Update

An automated tool that fetches daily Nairobi Securities Exchange (NSE) share prices and Kenyan Money Market Fund (MMF) yields and emails a formatted summary on your schedule.

---

## Project Files

* **`stocks_config.json`** — **The only file you need to edit.** Controls delivery time, days, recipients, and watchlists.
* **`stocks_mmf_update.py`** — The Python script that fetches market data and sends the email.
* **`requirements.txt`** — Lists the Python libraries required by the script.
* **`.github/workflows/stocks_mmf_update.yml`** — The repository-level entry point that runs this folder's automation in GitHub Actions.

---

## How to Change Settings (No Coding Required)

You can update the delivery schedule, email recipients, or tracked stocks/funds directly in your browser:
1. Click on **`stocks_config.json`** in the file list above.
2. Click the **Pencil icon** (Edit this file) in the top-right corner of the file viewer.
3. Update any of the values listed in the table below (keep all quotation marks `""` and commas `,` intact).
4. Click the green **Commit changes...** button to save.

### Settings Reference

| Setting | What It Controls | Example |
| :--- | :--- | :--- |
| **`timezone`** | Timezone used for the schedule | `"Africa/Nairobi"` |
| **`send_time`** | Delivery time in 24-hour format (use 15-minute intervals like `:00`, `:15`, `:30`, `:45`) | `"16:30"` (4:30 PM) |
| **`send_days`** | Days of the week to send updates | `["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]` |
| **`recipients`** | Email addresses that receive the report | `["name@gmail.com", "team@company.com"]` |
| **`email_subject`** | Subject line of the email | `"Daily NSE & MMF Market Update"` |
| **`include_nse`** | Show (`true`) or hide (`false`) the NSE stocks table | `true` |
| **`nse_watchlist`** | NSE companies to track (leave as `[]` to show the top rows) | `["Safaricom", "Equity", "KCB", "EABL"]` |
| **`include_mmf`** | Show (`true`) or hide (`false`) the Kenyan MMFs table | `true` |
| **`mmf_watchlist`** | Money Market Funds to track (leave as `[]` to show the top rows) | `["Cytonn", "Etica", "CIC", "Sanlam"]` |
| **`max_rows_if_empty`** | Number of rows shown if a watchlist is left empty (`[]`) | `10` |

> **Tip:** If GitHub underlines a line in red while editing `stocks_config.json`, check for a missing comma or quotation mark before saving.

---

## How to Send a Test Email Manually

Whenever you update your settings and want to preview the email immediately:

1. Click the **Actions** tab at the top of this GitHub repository.
2. Select **Daily NSE & MMF Email Update** from the left sidebar.
3. Click the **Run workflow** dropdown button on the right, then click the green **Run workflow** button.
4. Wait about 30–60 seconds and check your inbox.

---

## One-Time Technical Setup

If you are setting up this repository for the first time, configure Gmail credentials so GitHub Actions can send emails securely:

1. **Create a Google App Password:**
   * Enable **2-Step Verification** on the sender Google Account.
   * Go to **Google Account > Security > App passwords**, generate a 16-character password, and copy it without spaces.
2. **Add GitHub Repository Secrets:**
   * Go to **Settings > Secrets and variables > Actions** in this repository.
   * Click **New repository secret** and add:
     * **`EMAIL_SENDER`** — The Gmail address sending the updates.
     * **`EMAIL_APP_PASSWORD`** — The 16-character Google App Password.

When running the script locally, set `EMAIL_SENDER` and `EMAIL_APP_PASSWORD` in your terminal environment first. GitHub Actions secrets are only available to workflow runs. Do not store or commit your app password in the repository.
