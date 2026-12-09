"""Smoke-check that /api/chat starts returning HTTP 429 after 10 calls/minute.

Run from the repository root after installing requirements:
    python scripts/check_rate_limits.py
"""
from __future__ import annotations

import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import app  # noqa: E402


def main() -> int:
    client_ip = f"198.18.{secrets.randbelow(256)}.{secrets.randbelow(256)}"
    statuses = []
    with app.test_client() as client:
        for _ in range(11):
            response = client.post(
                "/api/chat", json={}, environ_overrides={"REMOTE_ADDR": client_ip}
            )
            statuses.append(response.status_code)
    if any(status not in {400, 503} for status in statuses[:10]) or statuses[10] != 429:
        print(f"FAIL: expected ten non-rate-limited validation/config responses then one 429; got {statuses}")
        return 1
    if not response.headers.get("Retry-After"):
        print("FAIL: rate-limited response did not include Retry-After")
        return 1
    print("PASS: /api/chat returned 429 with Retry-After on request 11.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
