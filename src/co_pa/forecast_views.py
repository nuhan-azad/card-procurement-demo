"""MDX views that the forecasting steps in Planning Analytics Workspace start from.

Views are created in cubes this project owns, are prefixed `CO_Fcst_`, and are only ever created
or replaced by name (never deleted).
"""

from __future__ import annotations

from dataclasses import dataclass

from .forecasting import DEMAND, Origin

CARD_DEMAND = "CO_Card_Demand"
DRIVERS = "CO_Demand_Drivers"
HISTORICAL = "Historical Actual"


@dataclass(frozen=True)
class ViewDef:
    cube: str
    name: str
    mdx: str
    purpose: str


def _members(dimension: str, names: list[str]) -> str:
    return "{" + ", ".join(f"[{dimension}].[{dimension}].[{n}]" for n in names) + "}"


def _demand_view(name: str, version: str, months: list[str], purpose: str) -> ViewDef:
    mdx = (
        f"SELECT {_members('CO_Time', months)} ON 0, "  # noqa: S608 - MDX, not SQL
        "{TM1FILTERBYLEVEL({TM1SUBSETALL([CO_Card_Type].[CO_Card_Type])}, 0)} ON 1 "
        f"FROM [{CARD_DEMAND}] "
        f"WHERE ([CO_Version].[CO_Version].[{version}], "
        f"[CO_Demand_Measure].[CO_Demand_Measure].[{DEMAND}])"
    )
    return ViewDef(CARD_DEMAND, name, mdx, purpose)


def build_views(
    history_months: list[str], horizon_months: list[str], origins: list[Origin]
) -> list[ViewDef]:
    holdout = [m for o in origins for m in o.holdout]
    views = [
        _demand_view(
            "CO_Fcst_History",
            HISTORICAL,
            history_months,
            "Source history for every native forecast (72 months, 4 cards).",
        ),
        _demand_view(
            "CO_Fcst_Univariate_Horizon",
            "Univariate Forecast",
            horizon_months,
            "Target of the univariate forecast, Jan 2025 to Dec 2032.",
        ),
        _demand_view(
            "CO_Fcst_Univariate_Outlier_Horizon",
            "Univariate Outlier Adjusted",
            horizon_months,
            "Target of the forecast with Adjust outliers turned on.",
        ),
        _demand_view(
            "CO_Fcst_Multivariate_Horizon",
            "Multivariate Forecast",
            horizon_months,
            "Target of the multivariate forecast.",
        ),
        _demand_view(
            "CO_Fcst_Backtest_Univariate",
            "Backtest Univariate",
            holdout,
            "Target of the backtest runs; only the held-back months are filled.",
        ),
        _demand_view(
            "CO_Fcst_Backtest_Multivariate",
            "Backtest Multivariate",
            holdout,
            "Target of the multivariate backtest runs.",
        ),
        _demand_view(
            "CO_Fcst_Seasonal_Naive",
            "Seasonal Naive Benchmark",
            holdout,
            "Benchmark values written by scripts/prepare_forecasting.py.",
        ),
    ]
    drivers_mdx = (
        f"SELECT {_members('CO_Time', history_months)} ON 0, "  # noqa: S608 - MDX, not SQL
        "{TM1FILTERBYLEVEL({TM1SUBSETALL([CO_Card_Type].[CO_Card_Type])}, 0)} * "
        "{TM1SUBSETALL([CO_Demand_Driver].[CO_Demand_Driver])} ON 1 "
        f"FROM [{DRIVERS}] "
        f"WHERE ([CO_Version].[CO_Version].[{HISTORICAL}])"
    )
    views.append(
        ViewDef(
            DRIVERS,
            "CO_Fcst_Driver_History",
            drivers_mdx,
            "Driver history (card x driver) used to forecast each driver natively first.",
        )
    )
    return views
