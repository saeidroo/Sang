from __future__ import annotations

import hashlib
import io
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from xml.etree import ElementTree


S3_ENDPOINT = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
SAMPLE_DATE = "2026-11-23"
SYMBOL = "BTCUSDT"
S3_NS = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}


def _list_objects(prefix: str, *, delimiter: str | None = None,
                  continuation_token: str | None = None):
    params = {"list-type": "2", "prefix": prefix, "max-keys": "1000"}
    if delimiter is not None:
        params["delimiter"] = delimiter
    if continuation_token is not None:
        params["continuation-token"] = continuation_token
    request = urllib.request.Request(
        S3_ENDPOINT + "/?" + urllib.parse.urlencode(params),
        headers={"User-Agent": "StormGenesis-Lesson10-ArchiveAudit/1.0"},
    )
    with urllib.request.urlopen(request, timeout=45) as response:
        body = response.read()
    root = ElementTree.fromstring(body)
    return root


def _download_verified_daily_kline(day: str):
    name = f"{SYMBOL}-1d-{day}.zip"
    key = f"data/spot/daily/klines/{SYMBOL}/1d/{name}"
    checksum_key = key + ".CHECKSUM"
    base = "https://data.binance.vision/"
    with urllib.request.urlopen(base + key, timeout=45) as response:
        archive = response.read()
        archive_last_modified = response.headers.get("Last-Modified")
    with urllib.request.urlopen(base + checksum_key, timeout=45) as response:
        checksum_text = response.read().decode("utf-8").strip()
    expected = checksum_text.split()[0].lower()
    actual = hashlib.sha256(archive).hexdigest()
    assert actual == expected, (day, expected, actual)
    with zipfile.ZipFile(io.BytesIO(archive)) as zf:
        csv_names = [name for name in zf.namelist() if name.endswith(".csv")]
        assert len(csv_names) == 1, zf.namelist()
        rows = zf.read(csv_names[0]).decode("utf-8").splitlines()
    assert rows, day
    fields = rows[-1].split(",")
    assert len(fields) >= 7, (day, rows[-1])
    close = float(fields[4])
    close_time_raw = int(fields[6])
    # Binance Spot archive timestamps are microseconds from 2025-01-01 onward.
    assert close_time_raw >= 1_000_000_000_000_000
    close_time_ms = close_time_raw // 1000
    assert close > 0
    assert close_time_ms > 0
    assert archive_last_modified
    available_at = datetime.strptime(
        archive_last_modified, "%a, %d %b %Y %H:%M:%S %Z"
    ).replace(tzinfo=timezone.utc)
    return {
        "day": day,
        "archive_bytes": len(archive),
        "sha256": actual,
        "available_at_ms": int(available_at.timestamp() * 1000),
        "close": close,
        "close_time_ms": close_time_ms,
    }


def test_binance_vision_archive_index_exposes_all_symbol_prefix_pages():
    prefixes = []
    token = None
    page_count = 0
    while True:
        root = _list_objects(
            "data/spot/daily/klines/",
            delimiter="/",
            continuation_token=token,
        )
        page_count += 1
        prefixes.extend(
            node.text for node in root.findall(
                "s3:CommonPrefixes/s3:Prefix", S3_NS
            ) if node.text
        )
        if root.findtext("s3:IsTruncated", namespaces=S3_NS) != "true":
            break
        token = root.findtext(
            "s3:NextContinuationToken", namespaces=S3_NS
        )
        assert token, ElementTree.tostring(root, encoding="unicode")[:2000]
    assert prefixes
    assert len(prefixes) == len(set(prefixes))
    assert any(value.endswith("/BTCUSDT/") for value in prefixes)
    print({
        "historical_symbol_prefix_count": len(prefixes),
        "index_pages": page_count,
        "sample_prefixes": prefixes[:8],
    }, flush=True)


def test_binance_btcusdt_daily_archives_have_checksum_and_publication_time():
    previous = _download_verified_daily_kline("2026-11-22")
    current = _download_verified_daily_kline(SAMPLE_DATE)
    assert previous["close_time_ms"] < current["close_time_ms"]
    assert current["available_at_ms"] >= current["close_time_ms"]
    print({
        "previous_day": previous,
        "snapshot_day": current,
        "return_pct": (current["close"] / previous["close"] - 1.0) * 100.0,
    }, flush=True)
