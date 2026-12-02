"""CLI entry point for the controlled public Nobitex smoke test."""
from __future__ import annotations

import json

from technical_brain.adapters.nobitex_smoke import run_smoke_test


if __name__ == "__main__":
    try:
        print(json.dumps(run_smoke_test(), ensure_ascii=False, sort_keys=True))
    except Exception as exc:
        print(json.dumps({
            "provider": "nobitex",
            "smoke_test": "FAILED",
            "reason": str(exc),
        }, ensure_ascii=False, sort_keys=True))
        raise SystemExit(1)
