"""Turn the files in `data/` into cube cells. No server access.

Every cell is validated against the model definition first, so a misspelt member fails here
instead of halfway through a write. Loading only ever sets individual input cells.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .errors import ConfigError
from .model_defs import PROJECT_ROOT, ModelDef
from .pricing import load_tiers

DATA_DIR = PROJECT_ROOT / "data"
Cell = tuple[tuple[str, ...], float | str]

# strategy_parameters.csv uses snake_case keys; the cube uses readable measure names.
STRATEGY_MEASURES = {
    "allocation_rule": "Allocation Rule",
    "demand_basis": "Demand Basis",
    "safety_stock_method": "Safety Stock Method",
    "allocation_share_supplier_a": "Allocation Share Supplier A",
    "safety_buffer_months": "Safety Buffer Months",
}
PROVENANCE_CODES = {"user_supplied": 1, "synthetic_overlay": 2}
HISTORY_VERSION = "Historical Actual"


@dataclass
class CubeLoad:
    cube: str
    cells: list[Cell]

    @property
    def count(self) -> int:
        return len(self.cells)


def _csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, encoding="utf-8-sig")


def _number(value: object) -> float:
    return float(value)  # type: ignore[arg-type]


def build_loads(model: ModelDef, data_dir: Path = DATA_DIR) -> list[CubeLoad]:
    hist, syn, ref = data_dir / "historical", data_dir / "synthetic", data_dir / "reference"
    loads: list[CubeLoad] = []

    demand = _csv(hist / "history_normalised.csv")
    cells: list[Cell] = []
    for r in demand.itertuples(index=False):
        base = (HISTORY_VERSION, r[0], r[1])
        cells.append(((*base, "Demand Volume"), _number(r[2])))
        code = PROVENANCE_CODES.get(str(r[3]))
        if code is None:
            raise ConfigError(f"Unknown Data Origin {r[3]!r} in history_normalised.csv")
        cells.append(((*base, "Provenance Code"), float(code)))
    loads.append(CubeLoad("CO_Card_Demand", cells))

    drivers = _csv(hist / "driver_history_normalised.csv")
    loads.append(
        CubeLoad(
            "CO_Demand_Drivers",
            [
                ((HISTORY_VERSION, r[0], r[1], r[2]), _number(r[3]))
                for r in drivers.itertuples(index=False)
            ],
        )
    )

    tiers = load_tiers(ref / "Supplier_Pricing_Final.csv")
    cells = []
    for (supplier, card), group in tiers.groupby(["supplier", "card"], sort=False):
        for rank, row in enumerate(group.sort_values("threshold").itertuples(index=False), start=1):
            key = (supplier, card, f"Tier {rank}")
            cells.append(((*key, "Order Threshold"), float(row.threshold)))
            cells.append(((*key, "Unit Cost"), float(row.unit_cost)))
    loads.append(CubeLoad("CO_Supplier_Pricing", cells))

    supply = _csv(syn / "supplier_parameters.csv")
    cells = []
    for _, row in supply.iterrows():
        for measure in ("Lead Time Months", "Monthly Capacity", "MOQ", "Min Share", "Max Share"):
            cells.append(
                ((str(row["Supplier"]), str(row["Card Type"]), measure), _number(row[measure]))
            )
    loads.append(CubeLoad("CO_Supply_Parameters", cells))

    inventory = _csv(syn / "inventory_parameters.csv")
    inv_columns = [c for c in inventory.columns if c not in ("Card Type", "Data Origin")]
    loads.append(
        CubeLoad(
            "CO_Inventory_Parameters",
            [
                ((str(row["Card Type"]), column), _number(row[column]))
                for _, row in inventory.iterrows()
                for column in inv_columns
            ],
        )
    )

    strategy = _csv(syn / "strategy_parameters.csv")
    cells = []
    for r in strategy.itertuples(index=False):
        measure = STRATEGY_MEASURES.get(str(r[1]))
        if measure is None:
            raise ConfigError(f"Unknown strategy parameter {r[1]!r}")
        is_text = measure in model.dimensions["CO_Strategy_Measure"].string_leaves
        cells.append(((r[0], measure), str(r[2]) if is_text else _number(r[2])))
    loads.append(CubeLoad("CO_Strategy_Parameters", cells))

    scenario = _csv(syn / "scenario_assumptions.csv")
    loads.append(
        CubeLoad(
            "CO_Scenario_Assumptions",
            [
                ((r[0], r[1], "Demand Multiplier"), _number(r[2]))
                for r in scenario.itertuples(index=False)
            ],
        )
    )

    receipts = _csv(syn / "scheduled_receipts.csv")
    strategies = model.dimensions["CO_Procurement_Strategy"].leaves
    demand_scenarios = model.dimensions["CO_Demand_Scenario"].leaves
    allocations = model.dimensions["CO_Allocation_Scenario"].leaves
    cells = []
    for strat in strategies:
        for dscen in demand_scenarios:
            for ascen in allocations:
                for r in receipts.itertuples(index=False):
                    cells.append(
                        (
                            (strat, dscen, ascen, r[1], r[0], r[2], "Scheduled Receipt Quantity"),
                            _number(r[3]),
                        )
                    )
    loads.append(CubeLoad("CO_Procurement_Orders", cells))
    return loads


def validate_loads(model: ModelDef, loads: list[CubeLoad]) -> list[str]:
    """Check cube names, coordinate length, member existence and value types."""
    problems: list[str] = []
    for load in loads:
        cube = model.cubes.get(load.cube)
        if cube is None:
            problems.append(f"{load.cube}: not a model cube")
            continue
        members = [
            {e.replace(" ", "").lower(): e for e in model.dimensions[d].elements}
            for d in cube.dimensions
        ]
        seen: set[tuple[str, ...]] = set()
        for coordinate, value in load.cells:
            if len(coordinate) != len(cube.dimensions):
                problems.append(f"{load.cube}: coordinate {coordinate} has the wrong length")
                continue
            for dim, lookup, element in zip(cube.dimensions, members, coordinate, strict=True):
                if element.replace(" ", "").lower() not in lookup:
                    problems.append(f"{load.cube}: {element!r} is not an element of {dim}")
            measure_dim = model.dimensions[cube.dimensions[-1]]
            if cube.dimensions[-1].endswith("Measure") and isinstance(value, str):
                if coordinate[-1] not in measure_dim.string_leaves:
                    problems.append(
                        f"{load.cube}: string value for numeric measure {coordinate[-1]!r}"
                    )
            elif isinstance(value, str):
                problems.append(f"{load.cube}: unexpected string value at {coordinate}")
            if coordinate in seen:
                problems.append(f"{load.cube}: duplicate cell {coordinate}")
            seen.add(coordinate)
    return problems
