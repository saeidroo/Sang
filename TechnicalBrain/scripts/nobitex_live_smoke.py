"""One-shot public Nobitex market-data smoke test; no credentials or trading.

This probe compares the latest 1m UDF BTCIRT close with the public BTCIRT
order-book last trade to detect the provider's quote-price scale. It emits
only a compact, non-sensitive verification summary.
"""
from __future__ import annotations

import json
import math
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


BASE_URL = "https://apiv2.nobitex.ir"
MAX_CANDLES = 500
MAX_CANDLE_AGE_SECONDS = 900


def _get_json(path: str, params: dict | None = None) -> dict:
    query = f"?{urlencode(params)}" if params else ""
    request = Request(
        f"{BASE_URL}{path}{query}",
        headers={"Accept": "application/json", "User-Agent": "TechnicalBrain-Smoke/0.1"},
        method="GET",
    )
    try:
        with urlopen(request, timeout=15) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise RuntimeError(f"HTTP_{exc.code}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"NETWORK_{type(exc).__name__}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("INVALID_JSON") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("INVALID_RESPONSE_ENVELOPE")
    return payload


def parse_latest_udf_close(payload: dict, *, now_s: int) -> tuple[int, float]:
    if payload.get("s") != "ok":
        raise RuntimeError(f"UDF_STATUS_{payload.get('s')}")
    keys = ("t", "o", "h", "l", "c", "v")
    arrays = [payload.get(key) for key in keys]
    if any(not isinstance(values, list) for values in arrays):
        raise RuntimeError("UDF_ARRAY_MISSING")
    lengths = {len(values) for values in arrays}
    if len(lengths) != 1:
        raise RuntimeError("UDF_ARRAY_LENGTH_MISMATCH")
    count = len(arrays[0])
    if not 1 <= count <= MAX_CANDLES:
        raise RuntimeError("UDF_ROW_COUNT_OUT_OF_RANGE")

    timestamps = arrays[0]
    if any(isinstance(value, bool) or not isinstance(value, int) or value <= 0
           for value in timestamps):
        raise RuntimeError("UDF_TIMESTAMP_INVALID")
    if timestamps != sorted(set(timestamps)):
        raise RuntimeError("UDF_TIMESTAMPS_NOT_STRICTLY_ASCENDING")
    latest = timestamps[-1]
    age = now_s - latest
    if age < 0:
        raise RuntimeError("UDF_TIMESTAMP_IN_FUTURE")
    if age > MAX_CANDLE_AGE_SECONDS:
        raise RuntimeError(f"UDF_LATEST_CANDLE_STALE:{age}s")

    prices = []
    for key in ("o", "h", "l", "c"):
        value = arrays[keys.index(key)][-1]
        if isinstance(value, bool):
            raise RuntimeError(f"UDF_{key.upper()}_INVALID")
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise RuntimeError(f"UDF_{key.upper()}_INVALID") from exc
        if not math.isfinite(number) or number <= 0:
            raise RuntimeError(f"UDF_{key.upper()}_INVALID")
        prices.append(number)
    opened, high, low, close = prices
    if high < max(opened, close, low) or low > min(opened, close, high):
        raise RuntimeError("UDF_OHLC_INCONSISTENT")

    volume = arrays[5][-1]
    try:
        volume_value = float(volume)
    except (TypeError, ValueError, OverflowError) as exc:
        raise RuntimeError("UDF_VOLUME_INVALID") from exc
    if not math.isfinite(volume_value) or volume_value < 0:
        raise RuntimeError("UDF_VOLUME_INVALID")
    return latest, close


def classify_price_scale(udf_close: float, orderbook_last: float) -> tuple[str, float]:
    if (not math.isfinite(udf_close) or not math.isfinite(orderbook_last)
            or udf_close <= 0 or orderbook_last <= 0):
        raise RuntimeError("PRICE_SCALE_INPUT_INVALID")
    ratio = orderbook_last / udf_close
    if 8.0 <= ratio <= 12.0:
        return "UDF_TOMAN_ORDERBOOK_RIAL_APPROX_10X", ratio
    if 0.8 <= ratio <= 1.2:
        return "UDF_AND_ORDERBOOK_SAME_SCALE", ratio
    raise RuntimeError(f"PRICE_SCALE_UNRESOLVED:{ratio:.6f}")


def run_smoke_test() -> dict:
    now_s = int(time.time())
    history = _get_json(
        "/market/udf/history",
        {
            "symbol": "BTCIRT",
            "resolution": "1",
            "from": now_s - 3600,
            "to": now_s,
            "page": 1,
        },
    )
    candle_time, udf_close = parse_latest_udf_close(history, now_s=now_s)

    orderbook = _get_json("/v3/orderbook/BTCIRT")
    if orderbook.get("status") != "ok":
        raise RuntimeError(f"ORDERBOOK_STATUS_{orderbook.get('status')}")
    raw_last = orderbook.get("lastTradePrice")
    if isinstance(raw_last, bool):
        raise RuntimeError("ORDERBOOK_LAST_PRICE_INVALID")
    try:
        orderbook_last = float(raw_last)
    except (TypeError, ValueError, OverflowError) as exc:
        raise RuntimeError("ORDERBOOK_LAST_PRICE_INVALID") from exc

    classification, ratio = classify_price_scale(udf_close, orderbook_last)
    return {
        "provider": "nobitex",
        "market": "BTCIRT spot",
        "network_requests": 2,
        "udf_resolution": "1m",
        "latest_candle_open_time_s": candle_time,
        "latest_candle_age_s": now_s - candle_time,
        "udf_to_orderbook_price_ratio": round(ratio, 6),
        "price_scale_classification": classification,
        "credentials_used": False,
        "trading_actions": 0,
    }


if __name__ == "__main__":
    try:
        print(json.dumps(run_smoke_test(), ensure_ascii=False, sort_keys=True))
    except Exception as exc:
        print(json.dumps({"provider": "nobitex", "smoke_test": "FAILED",
                          "reason": str(exc)}, ensure_ascii=False, sort_keys=True))
        raise SystemExit(1)
