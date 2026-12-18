#!/usr/bin/env python3
"""Write every enquiry to a CSV that opens in Excel or Google Sheets.

    sudo -u s2sforms python3 /opt/s2s-forms/export_csv.py > enquiries.csv
    sudo -u s2sforms python3 /opt/s2s-forms/export_csv.py --since 2026-12-01 > dec.csv
"""
import csv
import os
import sqlite3
import sys

DB_PATH = os.environ.get("S2S_DB_PATH", "/var/lib/s2s-forms/db.sqlite3")
COLUMNS = ["id", "created_at", "name", "school", "role", "city", "email", "phone",
           "interests", "message", "source", "optin", "email_status"]

def main():
    since = ""
    if len(sys.argv) == 3 and sys.argv[1] == "--since":
        since = sys.argv[2]
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    rows = conn.execute(
        f"SELECT {', '.join(COLUMNS)} FROM enquiries WHERE created_at >= ? ORDER BY id",
        (since,),
    )
    out = csv.writer(sys.stdout)
    out.writerow(COLUMNS)
    out.writerows(rows)

if __name__ == "__main__":
    main()
