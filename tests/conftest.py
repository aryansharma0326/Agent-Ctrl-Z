"""Shared test setup.

The undo router won't restore a meeting into the past. The test data uses fixed dates
(mostly November 2026), so "today" is fixed to Jan 1, 2026 for every test; tests about
the past-date rule set their own time.
"""
import os
os.environ["CTRLZ_NO_DOTENV"] = "1"   # never load a real .env (USE_REAL_GOOGLE, keys) in tests

from datetime import datetime, timezone

import pytest

from core import undo_router

TEST_TODAY = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(undo_router, "_now", lambda: TEST_TODAY)
