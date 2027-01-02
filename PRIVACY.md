# Privacy

Last updated: 2 January 2027

Ledger is a personal expense tracker. This page says what it keeps about you, why, for how long, and what you can do about it. [CONFIRM: who runs Ledger, as a person or a business, and how to reach them, for example an email address.]

## What Ledger keeps

- **Your account.** Your name, your email address and, if you set one, your password. The password is never stored: only a scrambled form of it (scrypt) that can check a password but can't be turned back into one.
- **Your expenses.** The amount, category, description, date and how you paid, for each expense you add or import. Nothing else about your spending is collected: Ledger never connects to your bank, cards or UPI apps.
- **Your sign-ins.** While you're signed in, a random code in a cookie (`ledger_session`) tells Ledger it's you. Ledger stores only a scrambled form of that code. It lasts until you close the browser and at most 12 hours, or 30 days if you tick "Keep me signed in".
- **Failed sign-ins.** After a wrong password or a sign-up attempt, Ledger notes the email address and the internet (IP) address it came from, to slow down anyone guessing passwords. These notes are deleted after 24 hours.
- **Email links.** When you sign up or reset your password, Ledger keeps a scrambled form of the link it emails you, until it's used or runs out (24 hours for sign-up, 30 minutes for a reset). A sign-up isn't saved as an account until you open the link.
- **Your theme.** If you switch between light and dark, a cookie (`ledger_theme`) remembers your choice for a year.

## What Ledger doesn't do

- It doesn't sell or share your data, and it doesn't show ads.
- It has no analytics or tracking: no third-party scripts watch what you do. Streamlit's own usage statistics are turned off.
- Nobody else can see your expenses. Every read and change is checked against the signed-in account on the server.

## Who else is involved

- **Email.** Sign-up and password emails are sent through [CONFIRM: your email provider, for example Gmail]. They receive your email address and the message, nothing about your spending.
- **Google sign-in**, if you use it. Google tells Ledger your name, your email address and an account number it keeps for you. Google's own privacy policy covers what Google keeps.
- **Hosting.** Ledger's database is a single file on the server it runs on. [CONFIRM: the hosting provider and the country the server is in.]

## How long it's kept

- Your account and expenses are kept until you delete them.
- A deleted expense can be restored for 30 days, then it's removed for good.
- Deleting your account removes it at once, with all your expenses and sign-ins.
- [CONFIRM: backups. If the server is backed up, say how often and how long each backup is kept, since a deleted account stays in older backups until they expire.]

## What you can do

- **Get a copy.** Your account menu has "Download my expenses (CSV)": every expense, in a file you can open in any spreadsheet or bring back into Ledger.
- **Change things.** Edit or delete any expense, and change your password, at any time.
- **Leave.** "Delete account" in your account menu removes your account and everything in it. It can't be undone.
- **Ask.** [CONFIRM: a contact address for privacy questions and requests.]

[CONFIRM: have this page checked against India's Digital Personal Data Protection Act, 2023, and the rules made under it, before Ledger is offered to the public. Nothing here claims Ledger already complies.]
