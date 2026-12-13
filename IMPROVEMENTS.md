# Ledger: every known flaw, and what to do about it

Written after reading every file and using the app as a brand-new user, on desktop
and on a phone-sized screen, on 13 December 2026.

**Severity**
- **High:** wrong numbers, lost trust, security risk, or a blocker for shipping.
- **Medium:** real friction or a real risk, but people can work around it.
- **Low:** polish.

**Effort**
- **S:** under an hour.
- **M:** half a day to a day.
- **L:** several days or more.

---

## 1. Data correctness: the numbers people see

| # | Flaw | Where | Sev | Effort | Fix |
|---|---|---|---|---|---|
| 1.1 | **The category defaults to Food & Drinks, and wrong categories go in silently.** In testing, Uber, Netflix and groceries were all filed as food, and every page then said "Food & Drinks is 100% of your spending". | Add dialog | High | M | Guess the category from the description (keyword rules, then what this user picked last time for the same words). Show the guess, and don't let a default decide. |
| 1.2 | **"Daily average" divides by days with spending, not days elapsed.** ₹30,000 over a 30-day month with 10 spending days shows ₹3,000/day instead of ₹1,000/day. It also says "Across 1 active days". | `views/overview.py` | High | S | Divide by calendar days in the period. Fix the plural. |
| 1.3 | **Money is stored as floating-point numbers** (SQLite `REAL`), so totals can drift by fractions of a paisa and comparisons can fail. | `db.py` | High | M | Store whole paise as integers (₹12.50 → 1250). Needs a migration (see 6.3). |
| 1.4 | **"Today" is the server's day, not the user's.** Everything uses `pd.Timestamp.today()`, `date.today()` and `datetime.now()` on the server. Once hosted, anyone in another timezone sees the wrong day, week and month near midnight, and the greeting is wrong. | everywhere | High (once hosted) | M | Use `st.context.timezone` and compute every "today" from that. Store it per user. |
| 1.5 | **Indian number formatting is missing.** ₹12,34,567 shows as ₹1,234,567, which reads as foreign to the main audience. | `ui.money` | Medium | S | Use lakh/crore grouping (a small formatter, or Babel with `en_IN`). |
| 1.6 | **The Analytics period counts back from your last expense, not today.** "1M" means the month before your latest expense, so if you stopped logging in August, "1M" shows July and August. | `views/analytics.py` | Medium | S | Count back from today, and say what range is shown ("15 Nov – 13 Dec"). |
| 1.7 | **"1M / 3M / 6M" are rolling windows, while Overview uses calendar months.** The same word, "month", means two different things. | Analytics vs Overview | Medium | S | Use one rule everywhere, or label them "Last 30 days" and "This month". |
| 1.8 | **The trend chart shows unlogged months as ₹0, but the forecast skips them.** One page shows a dip to zero, the other ignores it. | `ui.monthly_totals`, `predictor.py` | Medium | S | Show unlogged months as gaps (a broken line), not zero. |
| 1.9 | **"A typical expense is ₹1,375" uses the average,** then mentions the median. The median is the typical value. | `views/insights.py` | Low | S | Lead with the median. |
| 1.10 | **Undo after a delete re-creates the expense with a new id and creation time,** so it can move in the list and loses its history. | `ui._undo_delete` | Low | S | Soft-delete (a `deleted_at` column) and un-delete on Undo. |
| 1.11 | **The old-CSV import silently skips rows it can't read** and doesn't say how many it skipped. Dates are read day-first, so an American-style date (12/01) becomes 12 January. | `db.import_csv` | Medium | S | Report "Imported 42, skipped 2 (row 7: bad date…)". Show a preview before importing. |
| 1.12 | **Import is all-or-nothing in the wrong way.** Each row is a separate write, so a crash halfway leaves half an import, and clicking Import again duplicates rows. | `db.import_csv` | Medium | S | One transaction. Mark imported rows (or hash them) so a second import doesn't duplicate. |

## 2. Forecast

| # | Flaw | Sev | Effort | Fix |
|---|---|---|---|---|
| 2.1 | **It forecasts from almost no data.** After four expenses on one day it said "Expect about ₹13,113 in January". | High | S | Require about 14 days of logging, or 2 complete months for "next month". Before that, show "Keep logging, a forecast appears after two weeks". |
| 2.2 | **A new user's pace is divided by the whole month so far, not the days they've been logging.** Someone who signs up on the 13th and spends ₹5,500 that day gets a pace of ₹5,500 ÷ 13. | High | S | Count days from the first logged expense (or sign-up date), not from the 1st. |
| 2.3 | **A partial first month counts as a complete month** in the "typical month", so signing up on the 28th drags every future forecast down. | High | S | Exclude, or scale up, the first month if logging started mid-month. |
| 2.4 | **No uncertainty is shown.** One number reads like a promise. | Medium | M | Show a range ("₹9,000–₹14,000") from the spread of recent months. |
| 2.5 | **"Next month" is just the median of recent months.** It ignores known upcoming costs (rent, subscriptions, annual fees) and seasonality (festivals, December). | Medium | L | Model recurring expenses separately (see 9.3), then forecast the variable part. |
| 2.6 | **With one month of history, "next month" equals this month's projection.** That isn't a forecast, it's a repeat. | Medium | S | Fold into 2.1's minimum data rule. |
| 2.7 | **There's no per-category forecast** ("Food will be about ₹6k"), which is where forecasts become useful for budgets. | Medium | M | Per-category typical month. |
| 2.8 | **Chart labels "Dec 26" and "Jan 27" read as dates** (26 December). They mean December 2026 and January 2027. | Medium | S | Use "Dec 2026", or "Dec" with the year shown separately. |
| 2.9 | **The "so far" dot and the dotted projection line don't connect,** so the chart looks broken with little data. | Low | S | Draw so far → projection as one segment, then projection → forecast. |
| 2.10 | **"42% of projection" in the ring is hard to understand.** | Low | S | "₹5,499 of about ₹13,113" or "18 days to go". |
| 2.11 | **The hero repeats the same number twice** ("Expect ₹13,113 in January. December is on track for ₹13,113"). | Low | S | When they're equal, say it once. |

## 3. Insights

| # | Flaw | Sev | Effort | Fix |
|---|---|---|---|---|
| 3.1 | **Insights claim patterns from almost no data.** "You spend the most on Sundays" came from one Sunday. | High | S | A minimum amount of data per insight (e.g. weekday patterns need about 4 weeks). Hide or soften the rest. |
| 3.2 | **It suggests "Set a monthly budget"**, but there are no budgets. | High | M | Build budgets (9.1), or remove the suggestion. |
| 3.3 | **The advice is generic, hard-coded and sometimes absurd.** "Plan a few meals ahead" came from miscategorised Netflix and groceries. "Wait a day before bigger purchases" triggers on any average above a fixed ₹500. | High | M | Base advice on changes ("Food is up 32% on last month, mostly Swiggy") and on the user's own history, not fixed thresholds. |
| 3.4 | **The same fact repeats four times.** The hero, "biggest category", "most frequent category" and the breakdown often all name the same category. | Medium | S | Merge them. Show the most frequent category only when it differs from the biggest. |
| 3.5 | **Insights only cover all time.** The most useful insight, this month against last month, doesn't exist here. | High | M | Add a period selector, and lead with change over time. |
| 3.6 | **The busiest weekday is a raw total,** so a weekday that happens to occur five times in a month beats one that occurs four times. | Low | S | Average per occurrence of that weekday. |
| 3.7 | **The largest-expense insight changes the user's text to title case** ("Uber To Airport"). | Low | S | See 5.6. |
| 3.8 | **There are no "good news" insights** ("You spent 15% less on transport"), so the page reads as a telling-off. | Medium | S | Add positive changes. |
| 3.9 | **Unusual spending isn't detected.** The old CLI had "spending spike" detection; the web app dropped it. | Medium | M | Flag a day or expense well above the user's usual. |

## 4. Analytics

| # | Flaw | Sev | Effort | Fix |
|---|---|---|---|---|
| 4.1 | **It defaults to "All" time.** Most people want "this month" first. | Medium | S | Default to this month. Remember the last choice. |
| 4.2 | **There's no comparison with the previous period** on any tile. | Medium | M | "₹12,400, 8% less than last month". |
| 4.3 | **The donut and the bar list show the same data side by side.** | Low | S | Keep one, or make the donut interactive (click a slice to filter). |
| 4.4 | **"Largest expense" doesn't say what it was or when.** | Low | S | Add the description and date. |
| 4.5 | **Clicking a chart doesn't drill down.** You can't click a month or category to see its expenses. | Medium | M | Link to a filtered expense list. |
| 4.6 | **Filters aren't kept in the URL or across pages,** so you can't bookmark or share a view, and Back loses it. | Low | M | Sync filters with `st.query_params`. |
| 4.7 | **Axis labels show ₹5000 without a comma.** | Low | S | Set `tickformat`. |
| 4.8 | **With one month of data, the trend chart is a lone floating dot.** | Low | S | Under 2 months, show a sentence instead of a chart. |
| 4.9 | **The first screen on a laptop is only the title and filters.** The data starts below the fold. Too little information for a data page. | Medium | M | Shrink the hero on data pages, with numbers above the fold. |

## 5. Adding, editing and the expense list

| # | Flaw | Sev | Effort | Fix |
|---|---|---|---|---|
| 5.1 | **Five fields for every expense.** It's slow for the most frequent action in the app. | High | M | Amount + description, with the category guessed (1.1). Payment method and date collapsed under "More". |
| 5.2 | **The cursor starts in Description, not Amount.** | Medium | S | Put Amount first and focused, with a numeric keyboard on phones (`inputmode="decimal"`). |
| 5.3 | **The amount field has − and + steppers,** which are meaningless for money. | Low | S | Hide them. |
| 5.4 | **The "Press Enter to submit form" hint overlaps the placeholder.** | Low | S | Hide the hint with CSS, or move it. |
| 5.5 | **There's no "Save and add another"**, so the dialog closes after every entry. | Medium | S | Add a second button, or keep the dialog open with the fields cleared. |
| 5.6 | **The user's text is forced into title case** ("Chai And Samosa", "IPhone Case"). | Medium | S | Remove `text-transform: capitalize` and the `.title()` calls. Show what was typed. |
| 5.7 | **No quick repeat** for frequent expenses (daily chai, metro). | Medium | M | Chips for recent expenses: tap to log again. |
| 5.8 | **The date can't be in the future,** so planned payments can't be logged. | Low | S | Allow, with a "scheduled" state, or wait for recurring expenses (9.3). |
| 5.9 | **No time of day.** Expenses within a day are ordered only by when they were added. | Low | M | Optional time field. |
| 5.10 | **No search,** and no filtering of the list by category, amount or payment method. | High | M | A search box with filter chips above the list. |
| 5.11 | **The "All" view has no paging.** It creates two buttons per expense, so thousands of expenses make the page heavy. | Medium | S | Show 50, then "Show more". |
| 5.12 | **Day headers show no daily total.** | Low | S | "Today · ₹1,450". |
| 5.13 | **No sorting by amount.** | Low | S | A sort option. |
| 5.14 | **Edit and delete appear only on hover.** On a laptop that isn't obvious, and there's no right-click or swipe-to-delete on phones. | Medium | M | Make the row itself tappable to open edit, with Delete inside the edit dialog. |
| 5.15 | **No bulk actions** (select several to delete or re-categorise). | Low | M | Multi-select mode. |
| 5.16 | **No notes, tags or receipt photos.** | Low | L | Optional fields and image upload. |
| 5.17 | **Undo covers only the last action** and disappears after it's dismissed. | Low | M | Keep a short history ("Recently deleted", 30 days). |
| 5.18 | **The empty Overview says "Use Add expense in the bar at the top"**, but that button is hidden on Overview. | Medium | S | "Click Add expense above to record your first one." |
| 5.19 | **Analytics' empty state has the same wrong instruction.** | Low | S | Same fix. |

## 6. Storage and data handling

| # | Flaw | Sev | Effort | Fix |
|---|---|---|---|---|
| 6.1 | **No backups.** One corrupted or deleted file loses everyone's data. | High | S | A nightly copy using SQLite's online backup, kept for 30 days and stored off the machine. |
| 6.2 | **No data export.** Users can't download their own data, and India's DPDP Act gives people a right to access it. | High | S | "Download my data (CSV)" in the account menu. |
| 6.3 | **No way to change the database structure later.** Tables are created at start-up, with no versioning. | High | M | A `PRAGMA user_version` with numbered migration steps. Needed for 1.3. |
| 6.5 | **Data isn't encrypted on disk.** Anyone with the file can read every expense. | Medium | M | Disk encryption on the server, or SQLCipher. Document which. |
| 6.6 | **Every database call opens a new connection,** and one page view makes several calls. | Low | S | One connection per script run. |
| 6.7 | **There's no `updated_at` column or change history,** so "when did I change this?" can't be answered. | Low | S | Add `updated_at`. An audit table is optional. |
| 6.8 | **Database errors (locked file, full disk) show Streamlit's generic error.** | Medium | S | Catch them and show "Couldn't save. Try again in a moment", and log the details. |
| 6.9 | **Old sign-in failure records are cleaned up only when a new failure is recorded.** | Low | S | Clean up at start-up or daily. |
| 6.10 | **SQLite allows only one writer at a time.** Fine for now; a problem with many users or more than one server. | Medium (at scale) | L | Postgres when hosted for many users. |

## 7. Accounts and security

| # | Flaw | Sev | Effort | Fix |
|---|---|---|---|---|
| 7.1 | **No password reset.** A forgotten password means a lost account. | High | M | Email reset links (single-use, 30-minute expiry). Needs an email sender. |
| 7.2 | **No email verification.** Anyone can sign up with someone else's email, and the real owner then can't. | High | M | Verify by email link before the account is fully active. |
| 7.3 | **Anyone can lock someone out.** Five wrong passwords lock a known email for 15 minutes, again and again. | Medium | M | Lock per email and IP pair, add a CAPTCHA after a few failures, and keep a way in by email link. |
| 7.4 | **No two-factor authentication.** | Medium | M | Authenticator-app codes, with backup codes. |
| 7.5 | **The session cookie isn't `HttpOnly`,** because the page's own script sets it. | Medium | M | Have the web server in front set it, or move off Streamlit (10.1). |
| 7.6 | **No security headers** (Content Security Policy, frame protection, HSTS). Streamlit can't set them. | Medium | S | Set them in the web server in front. The motion script's injected inline code needs a nonce, or to be moved into a file. |
| 7.7 | **Sign-up isn't rate limited,** so a script could create unlimited accounts. | Medium | S | A per-IP limit and a CAPTCHA. |
| 7.8 | **Passwords aren't checked against known breaches.** | Low | S | Check against Have I Been Pwned (only a partial hash is sent). |
| 7.9 | **Sessions last 30 days with no idle timeout,** and there's no list of signed-in devices. | Low | M | Idle expiry, plus a "Your devices" list with sign-out for each. |
| 7.10 | **Sign-up reveals that an email has an account** ("There's already an account"). A deliberate trade-off, but it's there. | Low | M | Once verification exists (7.2), always say "Check your email". |
| 7.11 | **The per-IP lockout behind a web server would see the server's address,** not the visitor's. | Medium (once hosted) | S | Trust `X-Forwarded-For` from that server only. |
| 7.12 | **Password checks use a lot of CPU on purpose,** so a flood of sign-in attempts can slow everyone. | Medium (once hosted) | S | A rate limit at the web server. |
| 7.13 | **Deleting an account is immediate and permanent,** with no export first and no grace period. | Low | S | Offer an export in the delete dialog, and keep the data for 7 days before removing it. |
| 7.14 | **No security log** (sign-ins, password changes, deletions). | Low | M | An append-only event table. |
| 7.15 | **Safety against injected code relies on remembering to escape every value** in hand-built HTML strings. | Medium | M | A small template helper that escapes by default, and a test that renders hostile input on every page. |
| 7.16 | **Google sign-in has never been tested with real credentials.** | Medium | S | Test it once with a real Google client. |

## 8. Design, accessibility and mobile

| # | Flaw | Sev | Effort | Fix |
|---|---|---|---|---|
| 8.1 | **Icon-only buttons have no accessible name** (delete, edit, theme, close, account). Screen readers announce "button" and nothing else. | High (accessibility) | S | Give each one a name ("Delete Chai and samosa"), via a text label hidden with CSS or a small script. |
| 8.2 | **The busy indicator is hidden.** On a slow connection, a click gives no sign that anything is happening. | Medium | S | A slim custom progress bar under the nav while the page is updating. |
| 8.3 | **Streamlit's "connection lost" screen is unstyled** and breaks the look. | Low | S | Style it, or replace it with a friendly banner. |
| 8.4 | **The design copies Apple closely.** The fonts exist only on Apple devices, so on Windows and Android it falls back to Helvetica or Arial and looks different. It also has no identity of its own. | Medium | M | Choose a licensed web font, and give Ledger its own accent colour and wordmark. |
| 8.5 | **On mobile, expense names get cut off** ("Uber To Air…"), and the payment tag wraps onto its own line. | Medium | S | A two-line layout on narrow screens, with the amount on the first line. |
| 8.6 | **On mobile, the welcome message covers the navigation.** | Low | S | Place it below the nav. |
| 8.7 | **On mobile, "Insights" touches the screen edge,** and tabs could overflow on smaller phones. | Low | S | Make the tabs scroll sideways, or use a bottom tab bar. |
| 8.8 | **Not installable as an app, and no offline mode.** | Medium | L | A Progressive Web App (installable web app): hard on Streamlit (10.1). |
| 8.9 | **Theme choice isn't saved.** It resets to the system setting on every visit. | Low | S | Save it per user. |
| 8.10 | **Charts have no text alternative** for screen readers. | Low | S | A visually hidden summary under each chart. |
| 8.11 | **Count-up numbers may be read aloud repeatedly** by screen readers while they animate. | Low | S | `aria-live="off"`, with the final value in an `aria-label`. |
| 8.12 | **Category is shown by colour plus text.** Fine, but some category colours are close for colour-blind users. | Low | S | Check the palette with a colour-blindness simulator. |
| 8.13 | **Sections use big marketing-style headlines** ("Your spending at a glance.") on every page. It's pretty, but low density for repeat daily use. | Low | M | A compact mode for returning users. |
| 8.14 | **The browser icon is the emoji ◐.** | Low | S | A real favicon and app icon. |
| 8.15 | **No custom 404 page or error page.** | Low | S | Add them. |
| 8.16 | **The deprecated `use_container_width` option is used in 10 places.** It will break in a future Streamlit. | Medium | S | Replace with `width="stretch"`. |

## 9. Missing product features

In order of impact on whether people keep using it:

| # | Feature | Why | Effort |
|---|---|---|---|
| 9.1 | **Budgets**, per category and overall, with warnings ("80% used, 10 days left"). | The main reason people stay with a tracker. Insights already suggests it. | M |
| 9.2 | **Importing bank and UPI statements** (CSV/PDF from major banks, GPay, PhonePe). | Removes most manual typing. Biggest win in India. | L |
| 9.3 | **Recurring expenses** (rent, Netflix, gym, EMIs), logged automatically. | Saves typing and improves the forecast. | M |
| 9.4 | **Reminders** ("You haven't logged today"), by email or push. | Builds the logging habit. | M |
| 9.5 | **Search and export.** | Basic expectations. | S–M |
| 9.6 | **Income and savings rate.** | Spending alone is half the picture. | M |
| 9.7 | **Custom categories and sub-categories.** | Six fixed categories don't fit everyone. | M |
| 9.8 | **Shared expenses** (flatmates, couples), even a simple split. | A common need. | L |
| 9.9 | **Multiple currencies** (travel). | Travellers. | M |
| 9.10 | **Accounts and wallets** (cash, card, UPI balances). | "Paid with" is only a label today. | L |
| 9.11 | **Savings goals.** | Positive motivation. | M |
| 9.12 | **A monthly summary email or report** (PDF). | Brings people back. | M |
| 9.13 | **Onboarding:** choose categories, set a budget, import old data. | First-run guidance. | M |
| 9.14 | **A landing page** saying what Ledger is and why to use it. The first screen today is a bare sign-in form. | Conversion. | M |

## 10. Architecture and code

| # | Flaw | Sev | Effort | Fix |
|---|---|---|---|---|
| 10.1 | **The frontend depends on Streamlit's internal page structure** (test ids, generated class names). Any upgrade can break the look silently. Streamlit also can't do HttpOnly cookies, security headers, installable apps or push notifications. | High | L | Short term: pin the version and add visual tests. Long term: FastAPI plus a React or Svelte frontend if this goes public. |
| 10.2 | **Dependencies aren't pinned** (`streamlit>=1.50`, unpinned pandas, plotly and Authlib). A fresh install can get a breaking version. | High | S | Pin exact versions, plus a lock file. |
| 10.3 | **`ui.py` is 1,226 lines** of CSS, JavaScript, components, dialogs and charts in one file. The CSS lives inside a Python f-string with doubled braces, which is easy to break. | Medium | M | Split into `styles.css`, `motion.js`, `components.py`, `dialogs.py` and `charts.py`. |
| 10.4 | **Calculations live inside the page files,** mixed with HTML, so they're hard to test or reuse. | Medium | M | A `metrics.py` of pure functions, with tests. |
| 10.5 | **The old command-line tool is broken.** Choosing "Add expense" crashes with `TypeError: add_expense() missing 5 required positional arguments`; delete is broken the same way. It also still uses `expenses.csv`, not the database. | Medium | S | Remove it, or rebuild it on `db.py`. |
| 10.6 | **Logic is duplicated.** `analyzer.py` and `insights.py` repeat calculations the pages also do, differently. | Low | S | Delete them, or point them at `metrics.py`. |
| 10.7 | **`predictor.py` still reads `expenses.csv` by default** and its docstring says so. | Low | S | Require a table of expenses to be passed in. |
| 10.8 | **`auth.py` and `ui.py` import each other** (worked around with imports inside functions). | Low | S | Move the sign-in page into its own module. |
| 10.9 | **Styling is tied to widget keys** (`.st-key-txdel_…`). Renaming a key silently breaks the look, and nothing catches it. | Medium | S | Keep the keys in one place, or add a test that checks every styled key still exists. |
| 10.10 | **Session state keys are scattered magic strings** (`_user`, `toast`, `last_deleted`, `last_edited`, `auth_token`…). | Low | S | One module defining them. |
| 10.11 | **No CI.** The 93 tests only run when someone remembers. | High | S | A GitHub Actions workflow running pytest on every push. |
| 10.12 | **No browser tests in the repo.** The screenshot and timing scripts I used live in a temporary folder. | Medium | M | Playwright tests for sign-in, add, edit and delete, and a visual check of each page. |
| 10.13 | **No linting, formatting or type checking.** | Low | S | ruff plus mypy (or pyright) in CI. |
| 10.14 | **No logging** of errors or important events. Errors are hidden from users, so they're currently invisible to everyone. | High (once hosted) | S | Structured logging to a file or service. |
| 10.15 | **No deployment setup** (Dockerfile, web server config, environment settings). | High (to ship) | M | Dockerfile, a Caddyfile with HTTPS and headers, and a `.env` example. |
| 10.16 | **No monitoring or uptime checks.** | Medium (once hosted) | S | A health check plus an uptime service. |

## 11. Docs, naming and legal

| # | Flaw | Sev | Effort | Fix |
|---|---|---|---|---|
| 11.1 | **The name "Ledger" belongs to a well-known crypto wallet brand,** which is a trademark and search problem. Three names are in use: Ledger, "Smart Expense Tracker" (README and tab title), and `smart_expense_analyzer` (folder). | High (to ship) | M | Pick one distinctive name, check it's free, and use it everywhere. |
| 11.2 | **No privacy policy or terms.** Required for an app holding financial data, and expected under India's DPDP Act. | High (to ship) | M | Write both: what's stored, why, how to export and delete. |
| 11.3 | **The README's Screenshots section links to a folder that was deleted,** and its Features section describes the old design. | Medium | S | New screenshots and an updated features list. |
| 11.4 | **No contact, support or feedback channel** in the app. | Medium | S | A "Send feedback" link. |
| 11.5 | **The README shows a GitHub username and repository address.** Check it's the one you want public. | Low | S | Confirm. |
| 11.6 | **The new work is on a branch,** `accounts-security-and-speed`, not merged into `main` or pushed. | Medium | S | Merge and push when ready. |

---

## Suggested order

1. **Trust fixes (about 1 day):** 1.1, 1.2, 2.1–2.3, 3.1, 3.2, 3.4, 5.2–5.6, 5.18, 8.1, 8.16, 10.2, 10.11.
   Wrong or overconfident numbers are what make people leave.
2. **Data safety (about 1 day):** 1.3 with 6.3, 6.1, 6.2, 1.11, 1.12.
3. **Retention features (1–2 weeks):** budgets (9.1), recurring expenses (9.3), search and export (5.10, 9.5), faster entry (5.1, 5.5, 5.7).
4. **Decide on the platform before going public:** 10.1. If staying on Streamlit, do 10.15, 7.5, 7.6 and 7.11 behind a web server.
5. **Before real users:** 7.1, 7.2, 11.1, 11.2, 1.4, 10.14.
