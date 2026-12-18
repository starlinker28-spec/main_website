#!/usr/bin/env python3
"""Email again every enquiry whose email did not go out (status 'failed...' or
stuck at 'pending' for over 10 minutes). Run after fixing the app password:

    sudo -u s2sforms sh -c 'set -a; . /etc/s2s-forms.env; python3 /opt/s2s-forms/resend_failed.py'
"""
import time

import app

def main():
    app.logging.basicConfig(level=app.logging.INFO)
    cutoff = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 600))
    with app.db() as conn:
        rows = conn.execute(
            "SELECT * FROM enquiries WHERE email_status LIKE 'failed%' "
            "OR (email_status='pending' AND created_at < ?) ORDER BY id",
            (cutoff,),
        ).fetchall()
    print(f"{len(rows)} to resend")
    for r in rows:
        row = dict(r)
        try:
            app.send_email(app.build_email(row["id"], row))
            app.set_email_status(row["id"], "sent")
            print(f"#{row['id']} sent")
        except Exception as e:
            app.set_email_status(row["id"], f"failed: {type(e).__name__}: {e}")
            print(f"#{row['id']} failed again: {e}")

if __name__ == "__main__":
    main()
