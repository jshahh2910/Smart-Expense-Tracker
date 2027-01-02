"""Privacy: what Ledger keeps about you and what you can do about it (the text is PRIVACY.md)."""

import ui

ui.setup()
with ui.band("hero"):
    ui.hero("Privacy", "What Ledger keeps about you, and what you can do about it.")
with ui.band("privacy"):
    ui.privacy_doc()
