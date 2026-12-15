import os

os.environ["LEDGER_ENV"] = "test"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from ledger import config  # noqa: E402
from ledger.store import database  # noqa: E402


@pytest.fixture()
def client(tmp_path):
    config.configure(database_url=f"sqlite:///{tmp_path}/t.db", outbox_dir=tmp_path / "outbox",
                     pwned_check=False, auto_migrate=True, secret_key="k" * 48)
    database.reset()
    from ledger.api.app import create_app
    with TestClient(create_app()) as c:
        c.outbox = tmp_path / "outbox"
        yield c
    database.reset()
