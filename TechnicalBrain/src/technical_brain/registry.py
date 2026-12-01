"""Default standalone engine registry."""

from .engines.bos_choch import BOSCHOCHEngine
from .engines.fvg import FVGEngine
from .engines.ichimoku import IchimokuEngine
from .engines.liquidity import LiquiditySweepEngine
from .engines.market_structure import MarketStructureEngine
from .engines.momentum import MomentumEngine
from .engines.order_block import OrderBlockEngine
from .engines.supply_demand import SupplyDemandEngine
from .engines.trend import TrendEngine
from .engines.volatility import VolatilityEngine
from .engines.volume import VolumeEngine


def build_default_engines():
    """Create fresh engine instances for one analysis run."""
    return [
        MarketStructureEngine(),
        BOSCHOCHEngine(),
        TrendEngine(),
        MomentumEngine(),
        IchimokuEngine(),
        VolatilityEngine(),
        VolumeEngine(),
        FVGEngine(),
        OrderBlockEngine(),
        LiquiditySweepEngine(),
        SupplyDemandEngine(),
    ]
