#!/usr/bin/env python3
"""Seed2Sapling website form backend.

One small service, Python standard library only (nothing to pip install):

    POST /api/enquiry   save the enquiry to SQLite, then email the team
    GET  /api/health    "ok" if the service is up and the database opens

It listens on 127.0.0.1 only. nginx, which already serves the site on the
Lightsail box, forwards /api/ to it, so the forms post to the same domain
and no CORS is involved.

Every setting comes from environment variables (see config.example.env),
which systemd loads from /etc/s2s-forms.env. The Gmail app password lives
only in that file on the server, never in this repository.

The enquiry is written to the database BEFORE any email is attempted, and the
browser is answered as soon as the row is saved. Email goes out on a
background thread; if Gmail fails, the row is kept with email_status
'failed: ...' and nothing is lost (see export_csv.py and resend_failed.py).
"""

import json
import logging
import os
import re
import smtplib
import sqlite3
import threading
import time
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

# ---------------------------------------------------------------- settings

def env(name, default=""):
    return os.environ.get(name, default).strip()

DB_PATH = env("S2S_DB_PATH", "/var/lib/s2s-forms/db.sqlite3")
HOST = env("S2S_HOST", "127.0.0.1")
PORT = int(env("S2S_PORT", "8081"))

SMTP_HOST = env("S2S_SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(env("S2S_SMTP_PORT", "587"))
SMTP_USER = env("S2S_SMTP_USER")            # the mailbox the app password belongs to
SMTP_PASSWORD = env("S2S_SMTP_PASSWORD")    # the 16-character app password
MAIL_FROM_NAME = env("S2S_MAIL_FROM_NAME", "Seed2Sapling website")
MAIL_TO = [a.strip() for a in env("S2S_MAIL_TO", "pankaj@s2seducation.com,mrinal@s2seducation.com,gaurav@s2seducation.com").split(",") if a.strip()]
MAIL_CC = [a.strip() for a in env(
    "S2S_MAIL_CC", "",
).split(",") if a.strip()]
# 1 = log the email instead of sending it (for testing on a laptop)
SMTP_DRY_RUN = env("S2S_SMTP_DRY_RUN", "0") == "1"

# At most RATE_MAX submissions per IP address in RATE_WINDOW seconds.
RATE_MAX = int(env("S2S_RATE_MAX", "5"))
RATE_WINDOW = int(env("S2S_RATE_WINDOW", "600"))

MAX_BODY = 20_000  # bytes; a real enquiry is well under 5 KB

log = logging.getLogger("s2s-forms")

# ---------------------------------------------------------------- fields

# name -> (required, max length)
FIELDS = {
    "name":    (True, 200),
    "school":  (True, 300),
    "role":    (True, 100),
    "city":    (True, 100),
    "email":   (True, 254),
    "phone":   (True, 40),
    "message": (False, 5000),
    "source":  (False, 500),
    "optin":   (False, 10),
}
MAX_INTERESTS = 20
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS enquiries (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at    TEXT NOT NULL,             -- UTC, ISO 8601
    name          TEXT NOT NULL,
    school        TEXT NOT NULL,
    role          TEXT NOT NULL,
    city          TEXT NOT NULL,
    email         TEXT NOT NULL,
    phone         TEXT NOT NULL,
    interests     TEXT NOT NULL DEFAULT '',  -- '; ' separated
    message       TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL DEFAULT '',  -- page plus query string (UTM, ?interest=)
    optin         TEXT NOT NULL DEFAULT '',
    ip            TEXT NOT NULL DEFAULT '',
    user_agent    TEXT NOT NULL DEFAULT '',
    email_status  TEXT NOT NULL DEFAULT 'pending'  -- pending | sent | failed: <reason>
);
CREATE INDEX IF NOT EXISTS enquiries_created ON enquiries(created_at);
"""

# ---------------------------------------------------------------- database

def db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    folder = os.path.dirname(DB_PATH)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with db() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)

def save(row):
    with db() as conn:
        cur = conn.execute(
            """INSERT INTO enquiries
               (created_at, name, school, role, city, email, phone, interests,
                message, source, optin, ip, user_agent)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (row["created_at"], row["name"], row["school"], row["role"], row["city"],
             row["email"], row["phone"], row["interests"], row["message"],
             row["source"], row["optin"], row["ip"], row["user_agent"]),
        )
        return cur.lastrowid

def set_email_status(row_id, status):
    with db() as conn:
        conn.execute("UPDATE enquiries SET email_status=? WHERE id=?", (status[:500], row_id))

# ---------------------------------------------------------------- email

def one_line(s):
    """Header-safe: no CR/LF, so a visitor cannot inject extra headers."""
    return re.sub(r"[\r\n]+", " ", s).strip()

def build_email(row_id, row):
    msg = EmailMessage()
    msg["Subject"] = one_line(f"New website enquiry: {row['school']}, {row['city']}")[:200]
    msg["From"] = formataddr((MAIL_FROM_NAME, SMTP_USER or "noreply@s2seducation.com"))
    msg["To"] = ", ".join(MAIL_TO)
    if MAIL_CC:
        msg["Cc"] = ", ".join(MAIL_CC)
    if EMAIL_RE.match(row["email"]):
        # "Reply" in the inbox goes straight to the school.
        msg["Reply-To"] = formataddr((one_line(row["name"])[:100], one_line(row["email"])))
    msg["Message-ID"] = make_msgid(domain="s2seducation.com")
    lines = [
        f"Name:       {row['name']}",
        f"School:     {row['school']}",
        f"Role:       {row['role']}",
        f"City:       {row['city']}",
        f"Email:      {row['email']}",
        f"Phone:      {row['phone']}",
        f"Interested: {row['interests'] or '(none ticked)'}",
        f"Contact OK: {row['optin'] or '(not asked on this form)'}",
        f"Came from:  {row['source']}",
        f"Received:   {row['created_at']} UTC",
        f"Record #:   {row_id}",
        "",
        "Message:",
        row["message"] or "(none)",
        "",
        "Reply to this email to write straight back to them.",
    ]
    msg.set_content("\n".join(lines))
    return msg

def send_email(msg):
    if SMTP_DRY_RUN:
        log.info("DRY RUN, not sending:\n%s", msg)
        return
    if not (SMTP_USER and SMTP_PASSWORD):
        raise RuntimeError("S2S_SMTP_USER / S2S_SMTP_PASSWORD not set")
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as s:
        s.starttls()
        s.login(SMTP_USER, SMTP_PASSWORD)
        s.send_message(msg)  # sends to To + Cc

def email_in_background(row_id, row):
    def work():
        try:
            send_email(build_email(row_id, row))
            set_email_status(row_id, "sent")
        except Exception as e:  # keep the row; record why
            log.exception("email for enquiry %s failed", row_id)
            set_email_status(row_id, f"failed: {type(e).__name__}: {e}")
    threading.Thread(target=work, daemon=True).start()

# ---------------------------------------------------------------- rate limit

_hits = {}
_hits_lock = threading.Lock()

def rate_limited(ip):
    now = time.time()
    with _hits_lock:
        recent = [t for t in _hits.get(ip, []) if now - t < RATE_WINDOW]
        if len(recent) >= RATE_MAX:
            _hits[ip] = recent
            return True
        recent.append(now)
        _hits[ip] = recent
        if len(_hits) > 10_000:  # forget idle addresses
            for k in [k for k, v in _hits.items() if not v or now - v[-1] > RATE_WINDOW]:
                del _hits[k]
        return False

# ---------------------------------------------------------------- validation

def clean(form):
    """form: dict of name -> list of strings. Returns (row, errors)."""
    row, errors = {}, {}
    for name, (required, maxlen) in FIELDS.items():
        v = (form.get(name) or [""])[0].strip()
        if name != "message":
            v = one_line(v)  # single-line fields stay single-line
        if required and not v:
            errors[name] = "required"
        if len(v) > maxlen:
            errors[name] = "too long"
        row[name] = v[:maxlen]
    if row["email"] and not EMAIL_RE.match(row["email"]):
        errors["email"] = "invalid"
    interests = [i.strip()[:100] for i in form.get("interest", []) if i.strip()]
    row["interests"] = "; ".join(interests[:MAX_INTERESTS])
    return row, errors

# ---------------------------------------------------------------- http

class Handler(BaseHTTPRequestHandler):
    server_version = "s2s-forms"
    sys_version = ""

    def client_ip(self):
        # nginx sets X-Real-IP; we only listen on 127.0.0.1, so it is trustworthy.
        return (self.headers.get("X-Real-IP") or self.client_address[0])[:64]

    def reply(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        log.info("%s %s", self.client_ip(), fmt % args)

    def do_GET(self):
        if self.path.split("?")[0] == "/api/health":
            try:
                with db() as conn:
                    conn.execute("SELECT 1")
                return self.reply(200, {"ok": True})
            except Exception:
                log.exception("health check failed")
                return self.reply(500, {"ok": False})
        self.reply(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        if self.path.split("?")[0] != "/api/enquiry":
            return self.reply(404, {"ok": False, "error": "not found"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length <= 0 or length > MAX_BODY:
            return self.reply(413, {"ok": False, "error": "bad size"})
        raw = self.rfile.read(length).decode("utf-8", "replace")

        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype == "application/json":
            try:
                data = json.loads(raw)
            except ValueError:
                return self.reply(400, {"ok": False, "error": "bad json"})
            form = {k: (v if isinstance(v, list) else [v]) for k, v in data.items()}
            form = {k: [str(x) for x in v] for k, v in form.items()}
        else:
            form = parse_qs(raw, keep_blank_values=True)

        ip = self.client_ip()

        # Honeypot: real people never see the "website" field. Pretend success
        # so the bot learns nothing, and store nothing.
        if (form.get("website") or [""])[0].strip():
            log.info("honeypot hit from %s, dropped", ip)
            return self.reply(200, {"ok": True})

        if rate_limited(ip):
            return self.reply(429, {"ok": False, "error": "too many"})

        row, errors = clean(form)
        if errors:
            return self.reply(400, {"ok": False, "error": "invalid", "fields": errors})

        row["created_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        row["ip"] = ip
        row["user_agent"] = (self.headers.get("User-Agent") or "")[:300]
        try:
            row_id = save(row)
        except Exception:
            log.exception("could not save enquiry")
            return self.reply(500, {"ok": False, "error": "save failed"})

        email_in_background(row_id, row)
        return self.reply(200, {"ok": True})


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    init_db()
    if not SMTP_DRY_RUN and not (SMTP_USER and SMTP_PASSWORD):
        log.warning("SMTP credentials missing: enquiries will be saved but not emailed")
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    log.info("listening on %s:%s, database %s", HOST, PORT, DB_PATH)
    srv.serve_forever()


if __name__ == "__main__":
    main()
