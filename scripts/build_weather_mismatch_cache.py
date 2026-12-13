"""Build the portable weather/greenness anomaly payload from the local archive."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from routes.environmental_anomalies import ANALYSIS_CACHE_PATH, _build_mismatch_collection


def main():
    result = _build_mismatch_collection()
    ANALYSIS_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with ANALYSIS_CACHE_PATH.open("w", encoding="utf-8", newline="\n") as output:
        json.dump(result, output, separators=(",", ":"), ensure_ascii=False)
    print(f"Wrote {ANALYSIS_CACHE_PATH}")
    print(f"cells={result['summary']['cells']}; matched_months={result['summary']['matched_cell_months']}; bytes={ANALYSIS_CACHE_PATH.stat().st_size}")


if __name__ == "__main__":
    main()
