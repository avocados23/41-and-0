# 41-and-0

Initial data collection script for StatHead Basketball Player Season Finder exports.

## What it exports

The script exports StatHead Player Season Finder CSV pages for NBA player seasons where:

- Season is between `1986-87` and `2025-26` by default
- Regular season games started (`GS`) is greater than `20`
- Results are exported one StatHead page at a time because StatHead caps each page at 200 rows

CSV files are written by season:

```text
data/stathead_player_seasons/
  2025-26/
    page-001.csv
    page-002.csv
  2023-24/
    page-001.csv
```

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
```

## Authentication

Use your own StatHead account and comply with StatHead's terms for your subscription.

For Google OAuth, run a one-time visible browser login:

```bash
python scripts/scrape_stathead_player_seasons.py --login-only
```

Complete the Google login in the browser window, make sure the Player Season Finder page is accessible, then return to the terminal and press Enter.
The script saves the browser session cookies in `.stathead-auth.json`, which is ignored by git.

If you use direct StatHead credentials instead of Google OAuth, the script can also log in with environment variables:

```bash
export STATHEAD_EMAIL="you@example.com"
export STATHEAD_PASSWORD="your-password"
```

After either login path succeeds, normal scraper runs reuse `.stathead-auth.json`.

## Run

Export the default season range, newest to oldest:

```bash
python scripts/scrape_stathead_player_seasons.py
```

Export a custom range:

```bash
python scripts/scrape_stathead_player_seasons.py --start-season 1986 --end-season 2025
```

Re-fetch files that already exist:

```bash
python scripts/scrape_stathead_player_seasons.py --overwrite
```

## Notes

- The query URL is built in `scripts/scrape_stathead_player_seasons.py`.
- StatHead uses ending years in URL parameters, so `2025-26` maps to `year_min=2026` and `year_max=2026`.
- Pagination advances by `offset=200` until a CSV page contains fewer than 200 data rows.
