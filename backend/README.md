# Form backend

The contact page form and the homepage form post to `/api/enquiry`. This folder is the
small service behind that URL. It runs on the same Lightsail machine that already
serves the site with nginx.

```
browser ──POST /api/enquiry──▶ nginx (443) ──▶ app.py on 127.0.0.1:8081
                                                ├─ 1. saves a row in /var/lib/s2s-forms/db.sqlite3
                                                └─ 2. emails pankaj@, mrinal@, gaurav@
                                                      from manas@ through Gmail SMTP with an app password
```

- Python 3 standard library only: nothing to `pip install`.
- The row is saved **before** the email is tried, and the visitor sees "Thank you" only
  once it is saved. If Gmail fails, the enquiry is still in the database with
  `email_status = failed: ...`; fix the password and run `resend_failed.py`.
- The email's Reply-To is the school's address, so hitting Reply answers them.
- Spam, in layers:
  - the hidden "website" honeypot field: dropped silently;
  - at most 5 submissions per IP per 10 minutes (app), 10 requests a minute (nginx);
  - a spam score (see below): suspicious enquiries are **saved but not emailed**;
  - optional Cloudflare Turnstile "are you human" check (see below).

| File | What it is |
|---|---|
| `app.py` | the service |
| `config.example.env` | settings template, becomes `/etc/s2s-forms.env` |
| `s2s-forms.service` | systemd unit (starts on boot, restarts on crash) |
| `nginx-s2s-forms.conf` | the lines to add to the existing nginx site |
| `export_csv.py` | dump enquiries to a CSV for Excel / Google Sheets |
| `resend_failed.py` | email again any enquiry whose email failed |
| `backup.sh` | nightly database copy, 30 days kept |

## 1. Gmail app password

1. The emails are sent from `manas@s2seducation.com`; the app password is created on
   that account.
2. That account needs **2-Step Verification** on.
3. On Google Workspace, app passwords only appear if the admin allows them. If the
   page in step 4 says the setting is not available, ask whoever administers
   s2seducation.com in Google Workspace to allow it for that account.
4. Signed in as that mailbox: https://myaccount.google.com/apppasswords → create one
   named "website forms". Copy the 16 characters (spaces do not matter).

## 2. Install on the Lightsail server

SSH in (Lightsail console → Connect, or `ssh ubuntu@<ip>`), then:

```bash
sudo useradd --system --no-create-home --shell /usr/sbin/nologin s2sforms
```

Copy this folder up (from a computer with the repo):

```bash
scp -r backend ubuntu@<server-ip>:/tmp/s2s-forms
```

```bash
sudo mkdir -p /opt/s2s-forms && sudo cp /tmp/s2s-forms/* /opt/s2s-forms/ && sudo chmod 755 /opt/s2s-forms/*.py /opt/s2s-forms/backup.sh
```

Settings, with the app password filled in:

```bash
sudo cp /opt/s2s-forms/config.example.env /etc/s2s-forms.env && sudo nano /etc/s2s-forms.env
```

```bash
sudo chown root:s2sforms /etc/s2s-forms.env && sudo chmod 640 /etc/s2s-forms.env
```

Start the service:

```bash
sudo cp /opt/s2s-forms/s2s-forms.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now s2s-forms
```

```bash
curl -s http://127.0.0.1:8081/api/health
```

That should print `{"ok": true}`.

## 3. nginx

Open the site's config (usually `/etc/nginx/sites-available/default`; find it with
`grep -rl s2seducation /etc/nginx/`). Add the `limit_req_zone` line outside the
`server { }` blocks and the two `location` blocks inside the HTTPS `server { }` block, as
shown in `nginx-s2s-forms.conf`. Then:

```bash
sudo nginx -t && sudo systemctl reload nginx
```

```bash
curl -s https://www.s2seducation.com/api/health
```

## 4. Deploy the site pages

Upload the updated `contact.html` and `index.html` as usual. Do **not** copy `backend/`
into the web root (the nginx block above returns 404 for it anyway).

## 5. Test

Fill in the contact form on the live site. Within a minute the email should arrive, and:

```bash
sudo journalctl -u s2s-forms -n 50
```

shows the request. If the email did not come, the log says why (wrong password is
`SMTPAuthenticationError`).

## Everyday use

See all enquiries as a spreadsheet:

```bash
sudo -u s2sforms python3 /opt/s2s-forms/export_csv.py > ~/enquiries.csv
```

Then download it (`scp ubuntu@<server-ip>:enquiries.csv .`) and open it in Excel or
import it into Google Sheets. `--since 2026-12-01` limits it to recent ones.

Re-send emails that failed (after fixing the password):

```bash
sudo -u s2sforms sh -c 'set -a; . /etc/s2s-forms.env; python3 /opt/s2s-forms/resend_failed.py'
```

Change who receives the emails: edit `S2S_MAIL_TO` / `S2S_MAIL_CC` in
`/etc/s2s-forms.env`, then `sudo systemctl restart s2s-forms`.

Update the code: copy the new `app.py` into `/opt/s2s-forms/`, then
`sudo systemctl restart s2s-forms`. The database is not touched.

## Spam filter

Each enquiry gets a score; 2 or more (`S2S_SPAM_THRESHOLD`) means spam. It is still
saved, with `email_status` starting `spam:` and the reasons, but nobody is emailed.
The sender sees the normal thank-you, so bots learn nothing.

| Sign | Points |
|---|---|
| sent without the page's timer (posted straight at the API) | 2 |
| filled in faster than 3 seconds (`S2S_MIN_FILL_MS`) | 2 |
| a link in the name, school, city or message (bit.ly/... counts) | 2 |
| HTML tags such as `<a>` or `<b>` | 2 |
| a phone number typed as the name, school or city | 2 |
| a Gmail address padded with dots (d.e.n.s.@gmail.com) | 2 |
| "price" in another language (the "I want to know your price" bot) | 2 |
| message starts with a greeting in another language (Ciao, Hallo, Hola...) | 1 |
| "know your price" wording in English | 1 |
| phone number with fewer than 10 or more than 15 digits | 1 |
| name and school identical | 1 |

See what was caught, and check no real school is in there:

```bash
sudo -u s2sforms python3 /opt/s2s-forms/export_csv.py | grep ',spam:'
```

If a real enquiry was caught, write to them directly; it is all in the row.

## Cloudflare Turnstile (optional, free)

A "verify you are human" check from Cloudflare. Free, no limit on checks, and your
domain does **not** need to move to Cloudflare. Most people see only a small box
that ticks itself.

1. Sign up (free) at https://dash.cloudflare.com/sign-up, then open **Turnstile** in
   the left menu and **Add widget**.
2. Name: `s2seducation forms`. Hostnames: `s2seducation.com` and
   `www.s2seducation.com`. Widget mode: **Managed**. Create.
3. It shows a **Site Key** (public) and a **Secret Key** (private).
4. Site key: paste it between the quotes of `var TURNSTILE_SITEKEY='';` in **both**
   `contact.html` and `index.html` (commit it, or edit on the server).
5. Secret key: on the server, `sudo nano /etc/s2s-forms.env`, put it after
   `S2S_TURNSTILE_SECRET=`, then `sudo systemctl restart s2s-forms`.
6. Do steps 4 and 5 together: with only the secret set, every enquiry is refused;
   with only the site key set, the box shows but nothing is checked.

To switch it off again, empty both and restart the service.

## Backups

The database is one file. Lose the server, lose the enquiries, so back it up:

```bash
sudo crontab -e
```

and add:

```
15 2 * * * /opt/s2s-forms/backup.sh
```

That keeps 30 daily copies in `/var/backups/s2s-forms/`. They are on the same machine,
so also turn on **Lightsail automatic snapshots** (instance → Snapshots → Automatic
snapshots), or uncomment the `aws s3 cp` line in `backup.sh` to copy them off the box.

## Run it on a laptop (testing)

```bash
S2S_DB_PATH=./test.sqlite3 S2S_SMTP_DRY_RUN=1 python3 backend/app.py
```

Emails are printed to the terminal instead of sent.
