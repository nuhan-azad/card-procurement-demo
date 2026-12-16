"""Load the project's model definitions from `model/` and `config/` into plain data classes.

Nothing here talks to a server. `deploy_model.py` turns these objects into TM1py calls and the
tests inspect them directly, so one description drives both.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .connection import CO_PREFIX
from .errors import ConfigError

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = PROJECT_ROOT / "model"
SYNTHETIC_CONFIG = PROJECT_ROOT / "config" / "synthetic.yaml"

TIME_DIMENSION = "CO_Time"
MAX_LAG = 6
TIME_ATTRIBUTES = {
    "Year": "Numeric",
    "Month Number": "Numeric",
    "Period Type": "String",
    "Month Index": "Numeric",
    "Is History": "Numeric",
    "Is Horizon": "Numeric",
    "Horizon Index": "Numeric",
    "Horizon Months": "Numeric",
    "First Month": "String",
    "Last Month": "String",
    "Contract Year": "String",
    **{f"Lag {n}": "String" for n in range(0, MAX_LAG + 1)},
}


@dataclass
class DimensionDef:
    name: str
    leaves: list[str]
    consolidations: dict[str, list[str]] = field(default_factory=dict)
    attributes: dict[str, str] = field(default_factory=dict)
    attribute_values: dict[str, dict[str, str | float]] = field(default_factory=dict)
    string_leaves: set[str] = field(default_factory=set)

    @property
    def elements(self) -> list[str]:
        return [*self.leaves, *self.consolidations]

    @property
    def edges(self) -> list[tuple[str, str]]:
        return [(parent, child) for parent, kids in self.consolidations.items() for child in kids]


@dataclass
class CubeDef:
    name: str
    dimensions: list[str]
    rules: str = ""


@dataclass
class ProcessDef:
    name: str
    parameters: list[dict[str, str]]
    prolog: str = ""
    epilog: str = ""


@dataclass
class ModelDef:
    dimensions: dict[str, DimensionDef]
    cubes: dict[str, CubeDef]
    config: dict
    processes: dict[str, ProcessDef] = field(default_factory=dict)

    def cube_dimension_map(self) -> dict[str, list[str]]:
        return {name: cube.dimensions for name, cube in self.cubes.items()}


def _read_yaml(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"Cannot read model file {path.name}.") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path.name} must contain a mapping at the top level.")
    return data


def _require_co(name: str) -> None:
    if not name.startswith(CO_PREFIX):
        raise ConfigError(f"Project-owned object names must start with {CO_PREFIX!r}: {name!r}")


def month_label(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def build_time_dimension(cfg: dict) -> DimensionDef:
    """168 monthly leaves with Quarter, Year and All Periods consolidations plus attributes."""
    if int(cfg.get("contract_year_start_month", 1)) != 1:
        raise ConfigError(
            "contract_year_start_month other than 1 needs an alternate year hierarchy, which is "
            "not built. Only calendar contract years are supported."
        )
    hist_start_y, hist_start_m = (int(p) for p in str(cfg["history_start"]).split("-"))
    hist_end_y, hist_end_m = (int(p) for p in str(cfg["history_end"]).split("-"))
    hor_start_y, hor_start_m = (int(p) for p in str(cfg["horizon_start"]).split("-"))
    horizon_months = int(cfg["horizon_months"])

    first = hist_start_y * 12 + hist_start_m - 1
    hist_end = hist_end_y * 12 + hist_end_m - 1
    hor_start = hor_start_y * 12 + hor_start_m - 1
    last = hor_start + horizon_months - 1
    if hor_start != hist_end + 1:
        raise ConfigError("The horizon must start in the month after the history ends.")
    if first % 12 != 0 or last % 12 != 11:
        raise ConfigError("The time dimension must span whole calendar years.")

    months: list[str] = []
    values: dict[str, dict[str, str | float]] = {}
    consolidations: dict[str, list[str]] = {"All Periods": []}
    for idx, ordinal in enumerate(range(first, last + 1), start=1):
        year, month = divmod(ordinal, 12)
        year, month = year, month + 1
        label = month_label(year, month)
        months.append(label)
        in_hist = ordinal <= hist_end
        horizon_index = 0 if in_hist else ordinal - hor_start + 1
        attrs: dict[str, str | float] = {
            "Year": year,
            "Month Number": month,
            "Period Type": "Month",
            "Month Index": idx,
            "Is History": 1 if in_hist else 0,
            "Is Horizon": 0 if in_hist else 1,
            "Horizon Index": horizon_index,
            "Horizon Months": 0 if in_hist else 1,
            "First Month": label,
            "Last Month": label if not in_hist else "",
            "Contract Year": f"Y{year}",
        }
        for lag in range(0, MAX_LAG + 1):
            prev = ordinal - lag
            if prev < first:
                attrs[f"Lag {lag}"] = ""
            else:
                py, pm = divmod(prev, 12)
                attrs[f"Lag {lag}"] = month_label(py, pm + 1)
        values[label] = attrs

    for year in range(first // 12, last // 12 + 1):
        year_name = f"Y{year}"
        year_months = [m for m in months if m.startswith(f"{year:04d}-")]
        quarters = []
        for q in range(1, 5):
            q_name = f"{year:04d}-Q{q}"
            q_months = year_months[(q - 1) * 3 : q * 3]
            consolidations[q_name] = q_months
            quarters.append(q_name)
            values[q_name] = _period_attributes(q_months, values, "Quarter", year)
        consolidations[year_name] = quarters
        values[year_name] = _period_attributes(year_months, values, "Year", year)
        consolidations["All Periods"].append(year_name)

    values["All Periods"] = _period_attributes(months, values, "Total", 0)
    for name in list(values):
        if name not in months:
            for lag in range(0, MAX_LAG + 1):
                values[name][f"Lag {lag}"] = ""
    return DimensionDef(
        name=TIME_DIMENSION,
        leaves=months,
        consolidations=consolidations,
        attributes=dict(TIME_ATTRIBUTES),
        attribute_values=values,
    )


def _period_attributes(
    children: list[str], values: dict[str, dict[str, str | float]], period_type: str, year: int
) -> dict[str, str | float]:
    horizon = [m for m in children if values[m]["Is Horizon"] == 1]
    return {
        "Year": year,
        "Month Number": 0,
        "Period Type": period_type,
        "Month Index": 0,
        "Is History": 0,
        "Is Horizon": 0,
        "Horizon Index": 0,
        "Horizon Months": len(horizon),
        "First Month": horizon[0] if horizon else "",
        "Last Month": horizon[-1] if horizon else "",
        "Contract Year": f"Y{year}" if year else "",
    }


def load_model(model_dir: Path = MODEL_DIR, config_path: Path = SYNTHETIC_CONFIG) -> ModelDef:
    cfg = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    dimensions: dict[str, DimensionDef] = {}

    core = _read_yaml(model_dir / "dimensions" / "core.yaml")
    for spec in core["dimensions"]:
        _require_co(spec["name"])
        dimensions[spec["name"]] = DimensionDef(
            name=spec["name"],
            leaves=list(spec["leaves"]),
            consolidations={k: list(v) for k, v in spec.get("consolidations", {}).items()},
            attributes=dict(spec.get("attributes", {})),
            attribute_values={k: dict(v) for k, v in spec.get("attribute_values", {}).items()},
        )

    measures = _read_yaml(model_dir / "dimensions" / "measures.yaml")["measure_dimensions"]
    for name, members in measures.items():
        _require_co(name)
        dimensions[name] = DimensionDef(
            name=name,
            leaves=list(members),
            string_leaves={m for m, t in members.items() if t == "s"},
        )

    dimensions[TIME_DIMENSION] = build_time_dimension(cfg)

    cubes: dict[str, CubeDef] = {}
    for spec in _read_yaml(model_dir / "cubes" / "cubes.yaml")["cubes"]:
        _require_co(spec["name"])
        rules_path = model_dir / "rules" / f"{spec['name']}.rux"
        rules = rules_path.read_text(encoding="utf-8") if rules_path.is_file() else ""
        cubes[spec["name"]] = CubeDef(spec["name"], list(spec["dimensions"]), rules)
    processes: dict[str, ProcessDef] = {}
    for path in sorted((model_dir / "processes").glob("*.yaml")):
        spec = _read_yaml(path)
        _require_co(spec["name"])
        processes[spec["name"]] = ProcessDef(
            name=spec["name"],
            parameters=[dict(p) for p in spec.get("parameters", [])],
            prolog=spec.get("prolog", ""),
            epilog=spec.get("epilog", ""),
        )
    return ModelDef(dimensions=dimensions, cubes=cubes, config=cfg, processes=processes)


def validate_model(model: ModelDef) -> list[str]:
    """Structural problems that can be found without a server."""
    problems: list[str] = []
    for cube in model.cubes.values():
        for dim in cube.dimensions:
            if dim not in model.dimensions:
                problems.append(f"{cube.name}: dimension {dim} is not defined")
        if len(set(cube.dimensions)) != len(cube.dimensions):
            problems.append(f"{cube.name}: repeats a dimension")
    for dim in model.dimensions.values():
        names = [n.replace(" ", "").lower() for n in dim.elements]
        if len(set(names)) != len(names):
            problems.append(f"{dim.name}: duplicate element names")
        known = set(dim.elements)
        for parent, kids in dim.consolidations.items():
            problems.extend(
                f"{dim.name}: {parent} has unknown child {k!r}" for k in kids if k not in known
            )
        for element, attrs in dim.attribute_values.items():
            if element not in known:
                problems.append(f"{dim.name}: attribute values for unknown element {element!r}")
            problems.extend(
                f"{dim.name}: {element} sets undefined attribute {a!r}"
                for a in attrs
                if a not in dim.attributes
            )
    unused = {d for d in model.dimensions} - {d for c in model.cubes.values() for d in c.dimensions}
    problems.extend(f"dimension {d} is not used by any cube" for d in sorted(unused))
    return problems
