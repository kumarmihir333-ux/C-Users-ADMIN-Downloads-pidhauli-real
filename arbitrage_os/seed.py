from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .database import SessionLocal
from .models import MarketSignal


DATA_FILE = Path(__file__).resolve().parent / "data" / "eastern_india_network.json"


def network_data() -> dict:
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))


def seed_demo_signals() -> int:
    """Load non-verified illustrative signals so the dashboard works on first run."""
    rows = network_data().get("sample_signals", [])
    added = 0
    with SessionLocal.begin() as session:
        for item in rows:
            exists = session.query(MarketSignal).filter_by(title=item["title"], is_demo=True).first()
            if exists:
                continue
            row = dict(item)
            row["is_demo"] = True
            row["extra_data"] = row.pop("metadata", {})
            row["observed_at"] = datetime.now(timezone.utc)
            session.add(MarketSignal(**row))
            added += 1
    return added
