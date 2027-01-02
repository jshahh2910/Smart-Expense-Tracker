# Smart Expense Tracker

A modern personal finance dashboard built with **Python, Streamlit, Pandas, and Plotly**. The application helps users record expenses, visualize spending patterns, forecast future expenses, and generate personalized financial insights through an intuitive and interactive interface.

---

## Features

### Dashboard Overview
- Add and delete expenses
- View all recorded transactions
- Real-time expense management
- Clean and responsive interface

### Spending Analytics
- Total spending overview
- Transaction count
- Average expense
- Highest spending category
- Monthly spending trend
- Spending by category (Pie Chart)
- Category totals (Bar Chart)
- Date range and category filters

### Expense Forecasting
- End-of-month expense prediction
- Next-month expense prediction
- Monthly spending forecast graph
- Historical monthly spending table
- Forecast explanation
- Automatic spending trend analysis

### Spending Insights
- Highest spending category
- Largest transaction
- Most frequent category
- Average transaction value
- Category breakdown chart
- Automatic financial recommendations
- Personalized spending insights

---

## Tech Stack

- Python
- Streamlit
- Pandas
- Plotly
- SQLite (accounts and expenses)
- Authlib (Sign in with Google, through Streamlit's `st.login`)

---

## Project Structure

```
smart_expense_tracker/
│
├── overview.py          # entry point: sign-in gate, then navigation
├── auth.py              # accounts: passwords, sessions, lockout, Google, sign-in page
├── db.py                # SQLite storage: users, expenses, sessions (data/ledger.db)
├── ui.py                # design system: tokens, CSS, nav bar, account menu, dialogs, charts
├── requirements.txt
├── requirements-dev.txt # adds pytest
│
├── .streamlit/
│   ├── config.toml              # security settings (XSRF on, no stack traces shown)
│   └── secrets.toml.example     # template for Sign in with Google
│
├── tests/
│   ├── test_app.py      # headless app tests (Streamlit AppTest)
│   ├── test_auth.py     # security: passwords, sessions, lockout, isolation, input
│   └── test_predictor.py
│
├── views/
│   ├── overview.py
│   ├── analytics.py
│   ├── forecast.py
│   └── insights.py
│
├── predictor.py         # forecasting model
├── analyzer.py          # } the original command-line tool, which still
├── insights.py          # } works on a local expenses.csv
├── expense_manager.py   # }
│
└── README.md
```

---

## Installation

Clone the repository

```bash
git clone https://github.com/jshahh2910/smart-expense-tracker.git
```

Navigate to the project directory

```bash
cd smart-expense-tracker
```

Install the required packages

```bash
pip install -r requirements.txt
```

Run the application

```bash
streamlit run overview.py
```

Create an account on the sign-in page. If an `expenses.csv` from before accounts is in the
project folder, the first account created is offered a one-click import.

---

## Tests

The tests run every page headlessly against a temporary database and a test account, so your real data is never touched.

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

They check that:

- every page renders, with and without data;
- adding, editing and deleting expenses works, and Undo reverses edits and deletes;
- the forecast model behaves as expected;
- the security rules in the next section hold.

---

## Security

**Accounts**
- Every expense belongs to one account. Every database query is filtered by the signed-in user's id.
- One account can never read or delete another account's expenses, even by guessing an expense id.
- All SQL is parameterised.

**Passwords**
- Hashed with scrypt and a random salt per user; the plain password is never stored.
- Must be at least 8 characters, not a common password, and not your email or name.
- 5 wrong attempts lock that email for 15 minutes. 20 failures from one IP address lock that address.
- A wrong password and an unknown email give the same message and take the same time, so the sign-in form can't be used to find out who has an account.
- Sign-up never says whether an email already has an account: either way the answer is "Check your email". A new address gets a link that makes the account; an address that already has one gets an email saying so. Sign-ups are also limited: 10 an hour from one address and 30 an hour in all.
- Typing your password again (to change it, or to delete your account) counts against the same 5-try limit, so a session left open on someone else's laptop can't be used to guess it.
- Google sign-in only makes or links an account for an email address Google has confirmed.

**Sessions**
- Sessions use a random 256-bit token stored in a cookie with `SameSite=Strict`. The cookie is marked `Secure` when served over HTTPS.
- The database keeps only a SHA-256 hash of each token.
- Signing out deletes the session on the server.
- Changing your password signs out your other devices.
- "Keep me signed in" lasts 30 days. Without it, the session ends when you close the browser, and after 12 hours at most.

**Input**
- Amounts must be positive, finite and at most ₹1 crore. Dates can't be in the future. Category and payment method must come from the lists.
- Descriptions are stripped of control characters and capped at 120 characters.
- Everything a user types is HTML-escaped before it's displayed.

**Your data**
- You can delete your account from the account menu. That permanently removes the account, its expenses and its sessions.
- The database file is created readable only by your user account on the machine.

**Settings** (`.streamlit/config.toml`)
- The app listens on this computer only (`address = "localhost"`), so other devices on your Wi-Fi can't reach it. Plain HTTP would send passwords and the session cookie unencrypted across the network. To use it from a phone, serve it over HTTPS first (below), then change the address.
- XSRF protection and CORS are on.
- Error details are hidden from visitors.
- File uploads are capped.
- The database and `secrets.toml` are git-ignored.

**Before putting it on the internet**
- Serve it over HTTPS behind a reverse proxy (Caddy or nginx). Add security headers there and a rate limit on the whole site. Set `LEDGER_TRUSTED_PROXY=1` so the sign-in limits count each visitor's own address (see `deploy/CHECKLIST.md`).
- The session cookie is set by the page's own script, so it can't be `HttpOnly`. Every bit of user input is escaped, which closes the usual way to steal it. If you need `HttpOnly`, the proxy can set the cookie instead.
- Move from SQLite to a hosted Postgres if more than one server will run the app.
- Password reset links are sent by email (see `setup_email.py`). Links are single-use, last 30 minutes, and are stored only as a hash.
- Back up the database every day with `python3 backup.py` (see `deploy/CHECKLIST.md`).

### Sign in with Google

1. In Google Cloud Console, go to **APIs & Services → Credentials → Create credentials → OAuth client ID**. Choose **Web application**.
2. Add `http://localhost:8501/oauth2callback` as an authorised redirect URI. For a deployed app, use your HTTPS address instead.
3. Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and fill in:
   - the client ID;
   - the client secret;
   - a random `cookie_secret`: `python3 -c "import secrets; print(secrets.token_hex(32))"`.
4. Restart the app. **Continue with Google** appears on the sign-in page.

If a Google account's verified email matches an existing Ledger account, the two are linked, so either way of signing in reaches the same expenses.

---

## Screenshots

### Dashboard Overview

![Overview 1](screenshots/overview/overview-1.png)
![Overview 2](screenshots/overview/overview-2.png)

### Analytics

![Analytics 1](screenshots/analytics/analytics-1.png)
![Analytics 2](screenshots/analytics/analytics-2.png)

### Forecast

![Forecast 1](screenshots/forecast/forecast-1.png)
![Forecast 2](screenshots/forecast/forecast-2.png)

### Insights

![Insights 1](screenshots/insight/insights-1.png)
![Insights 2](screenshots/insight/insights-2.png)

---

## Forecasting

The forecasting module estimates future spending using historical monthly expense data. It provides:

- Predicted end-of-month spending
- Predicted next-month spending
- Monthly spending forecast visualization
- Spending trend interpretation

---

## Key Highlights

- Interactive Streamlit dashboard
- Real-time KPI metrics
- Dynamic filtering
- Interactive Plotly visualizations
- Expense forecasting
- Automated spending insights
- Clean and modular project architecture

---

## Future Improvements

- Password reset by email
- Two-factor authentication
- Monthly budget planning
- Savings goal tracking
- Export reports (CSV/PDF)

---

## Author

**Jash Milan Shah**

Computer Science (AI & ML) Student

---

## License

This project is licensed under the MIT License.