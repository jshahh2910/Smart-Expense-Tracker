# Putting Ledger online: checklist

Ledger holds people's spending. Go through this list before anyone other than you signs up, and
again after every upgrade. Each item says what to do and how to check it.

## 1. Before the first deploy

- [ ] **Make the GitHub repository private**, or remove the old data from its history first. Earlier
      commits contain real expenses.
- [ ] **Fill in every `[CONFIRM: …]` in `PRIVACY.md`**: who runs Ledger, the contact address, the
      email provider, the hosting company and country, and backups. Have someone who knows the
      DPDP Act 2023 read it.
- [ ] **Copy only the code to the server.** Leave `data/`, `ledger.db`, `expenses.csv` and
      `.streamlit/secrets.toml` behind. (`expenses.csv` is offered as an import to the first account
      on a machine.)

## 2. Settings

Set these as environment variables for the service, or in `.streamlit/secrets.toml` (mode 600,
never committed).

| Setting | What it is |
|---|---|
| `LEDGER_DB` | Full path of the database, e.g. `/srv/ledger/data/ledger.db`. The folder must not be served by the web server. |
| `LEDGER_STREAMLIT_URL` or `[app] url` | The public `https://` address. Email links are built from this, never from the request. |
| `LEDGER_SMTP_HOST`, `_PORT`, `_USER`, `_PASSWORD`, `_FROM` | The mail server. Without a host, emails go to `data/outbox/` and nobody receives them. Test with `python3 setup_email.py`. |
| `LEDGER_TRUSTED_PROXY=1` | Set this **only** when a reverse proxy is in front (below). Then the sign-in limits count each visitor's real address. Without it, behind a proxy, those limits don't apply per person. |
| `LEDGER_DEFAULT_TZ` | Leave as `Asia/Kolkata` unless most people are elsewhere. |
| `[auth.google]` | Only if you want Google sign-in. Its `redirect_uri` must be `https://<your address>/oauth2callback`, and the same address must be listed in Google Cloud Console. |

Check: sign up with a real address and receive the confirmation email. The link in it starts with
your `https://` address.

## 3. HTTPS and the reverse proxy

Streamlit stays on `localhost` (`.streamlit/config.toml` already says so). Only the proxy faces the
internet. Caddy gets and renews the certificate itself:

```caddy
ledger.example.in {
    encode zstd gzip
    header {
        Strict-Transport-Security "max-age=31536000"
        X-Content-Type-Options "nosniff"
        Referrer-Policy "no-referrer"
        X-Frame-Options "SAMEORIGIN"
        Content-Security-Policy "frame-ancestors 'self'"
        Permissions-Policy "camera=(), microphone=(), geolocation=()"
        X-Robots-Tag "noindex, nofollow"
        -Server
    }
    reverse_proxy 127.0.0.1:8501
}
```

- `Referrer-Policy: no-referrer` keeps the token in a `?reset=` or `?confirm=` link from reaching
  any other site.
- `X-Robots-Tag` keeps search engines off the app. The landing page (`landing/`) is served
  separately, without it.
- Caddy passes websockets through, and it writes the visitor's address into `X-Forwarded-For`,
  which `LEDGER_TRUSTED_PROXY=1` reads.

Check:
- `curl -sI https://<address>` shows the headers above.
- `http://` redirects to `https://`.
- After signing in, your browser's developer tools show the `ledger_session` cookie marked
  `Secure` and `SameSite=Strict`.

## 4. Backups

```sh
# every night at 03:15, keep two weeks
15 3 * * *  cd /srv/ledger && LEDGER_DB=/srv/ledger/data/ledger.db python3 backup.py --keep 14
```

- `backup.py` copies the database safely while the app runs. It checks each copy and makes it
  private (folder 700, files 600). If anything fails, it exits with an error.
- Copy `data/backups/` to a second place, such as another disk or an encrypted cloud folder. A
  backup on the same disk is lost with that disk.
- **Practise a restore once:** stop the app, copy a backup over the database, delete the `-wal` and
  `-shm` files beside it, then start the app and sign in.

## 5. Upgrades

- [ ] Run `python3 backup.py` first.
- [ ] Database changes only go forward. The app upgrades the database the first time it opens it
      (`PRAGMA user_version`). To undo an upgrade, restore the backup with the old code.
- [ ] Run `python -m pytest tests` on the server's Python before restarting the service.

## 6. Logs

- When a page fails, the visitor sees a short code, and the same code appears in the log
  (`ledger.app`) with the error. Search the log for the code someone quotes.
- Logs can contain parts of an error, so keep them readable by the service account only and delete
  them after 30 days (for example with `logrotate`).
- Nothing logs passwords, tokens or email links.

## 7. Old Supabase project

If the old Supabase project is ever restored, run `deploy/supabase-lockdown.sql` in its SQL editor
straight away. Its tables were readable with the public key.
