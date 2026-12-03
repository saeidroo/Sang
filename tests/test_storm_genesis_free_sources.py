from backend.learning.storm_genesis_free_sources import (
    SOURCES,
    get_free_sources,
    source_ids_by_domain,
    validate_source_selection,
)


def test_free_registry_has_multiple_independent_domains():
    assert len(SOURCES) >= 20
    domains = source_ids_by_domain()
    assert {"ohlcv_trades_derivatives", "onchain_network", "macro_rates_economics",
            "news_events", "sentiment"} <= set(domains)


def test_free_archive_routes_include_kraken_and_okx():
    ids = {source.provider_id for source in SOURCES}
    assert {"kraken_ohlcvt_archive", "kraken_trade_archive", "okx_historical_archive",
            "coinmarketcap_basic"} <= ids


def test_all_provider_ids_are_unique():
    ids = [source.provider_id for source in SOURCES]
    assert len(ids) == len(set(ids))


def test_free_source_selection_accepts_known_ids():
    ok, errors = validate_source_selection(["binance_vision", "coinmetrics_community"])
    assert ok
    assert errors == []


def test_free_source_selection_rejects_unknown_and_non_string_ids():
    ok, errors = validate_source_selection(["made_up_provider", 7])
    assert not ok
    assert len(errors) == 2


def test_registry_is_metadata_only_and_discloses_limits():
    entries = get_free_sources()
    assert entries
    for entry in entries:
        assert entry["official_url"].startswith("https://")
        assert entry["limitations"]
        assert entry["access"]
        assert entry["history"]


def test_domain_filter_returns_expected_sources():
    assert any(item["provider_id"] == "mempool_space" for item in get_free_sources("onchain"))
    assert any(item["provider_id"] == "fred_alfred" for item in get_free_sources("macro"))
    assert any(item["provider_id"] == "gdelt" for item in get_free_sources("news"))
    assert get_free_sources("domain_that_does_not_exist") == []


def test_string_is_not_accepted_as_provider_id_iterable():
    ok, errors = validate_source_selection("binance_vision")
    assert not ok
    assert errors == ["provider_ids_must_be_an_iterable_of_ids"]
