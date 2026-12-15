"""Ledger: the API and the domain logic behind the Ledger apps (iPhone, Android and web).

    ledger.domain    pure calculations: forecasts, insights, analytics, budgets, recurring
    ledger.store     the database: models and migrations
    ledger.services  sign-in security, email, rate limits, the security log
    ledger.api       the HTTP API the apps talk to
    ledger.jobs      scheduled work: recurring expenses, reminders, reports, backups, clean-up
"""

__version__ = "2.0.0"
