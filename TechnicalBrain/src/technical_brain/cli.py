"""JSON command-line interface for offline analysis."""

import argparse
import json
import sys
from dataclasses import asdict

from .contracts import AnalysisRequest, Candle
from .runner import run_analysis


def _load_request(path: str) -> AnalysisRequest:
    with open(path, "r", encoding="utf-8") as handle:
        raw = json.load(handle)
    candles = tuple(Candle(**item) for item in raw["candles"])
    return AnalysisRequest(
        symbol=raw["symbol"],
        timeframe=raw["timeframe"],
        as_of_ms=int(raw["as_of_ms"]),
        candles=candles,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Independent offline TechnicalBrain")
    parser.add_argument("--input", required=True, help="Path to historical OHLCV JSON")
    args = parser.parse_args()
    try:
        result = run_analysis(_load_request(args.input))
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"error": type(exc).__name__, "message": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
