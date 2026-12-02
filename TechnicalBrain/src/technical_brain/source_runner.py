"""Run the independent analysis brain from a provenance-aware Spot source."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from .adapters.fallback import SourceFetchResult, SpotProvider, fetch_spot_ohlcv_with_fallback
from .contracts import BrainResult, EngineResult
from .runner import run_analysis


@dataclass(frozen=True)
class SourcedAnalysisResult:
    source: SourceFetchResult
    analysis: BrainResult | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source.to_dict(),
            "analysis": self.analysis.to_dict() if self.analysis is not None else None,
        }


def run_analysis_from_spot_source(
    *,
    base_asset: str,
    quote_asset: str,
    timeframe: str,
    start_time_ms: int,
    end_time_ms: int,
    as_of_ms: int,
    engines: Sequence[Callable[..., EngineResult]] | None = None,
    provider_order: Sequence[str] | None = None,
    providers: Sequence[SpotProvider] | None = None,
    min_candles: int = 1,
    timeout: float = 10.0,
) -> SourcedAnalysisResult:
    """Fetch one historical provider result, then invoke the normal Runner.

    This performs a bounded public/private historical REST read only. It does
    not poll, open a stream, place orders, or connect to a parent application.
    """
    source = fetch_spot_ohlcv_with_fallback(
        base_asset=base_asset,
        quote_asset=quote_asset,
        timeframe=timeframe,
        start_time_ms=start_time_ms,
        end_time_ms=end_time_ms,
        as_of_ms=as_of_ms,
        provider_order=provider_order,
        providers=providers,
        min_candles=min_candles,
        timeout=timeout,
    )
    if source.request is None:
        return SourcedAnalysisResult(source, None)
    selected_engines = list(engines) if engines is not None else None
    return SourcedAnalysisResult(source, run_analysis(source.request, selected_engines))
