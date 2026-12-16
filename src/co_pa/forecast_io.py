"""Server-side reads and writes for Phase 4. Everything that writes is gated by the caller."""

from __future__ import annotations

from TM1py import MDXView, TM1Service

from .forecast_views import CARD_DEMAND, ViewDef
from .forecasting import DEMAND, LOWER, PROVENANCE, UPPER, Point, metrics

VALIDATION_CUBE = "CO_Forecast_Validation"
CHUNK = 500


def read_measure(
    service: TM1Service,
    version: str,
    cards: list[str],
    months: list[str],
    measure: str = DEMAND,
) -> dict[str, dict[str, float | None]]:
    """card -> month -> value, None for an empty cell."""
    dims = service.cubes.get_dimension_names(CARD_DEMAND)
    coords = [(version, c, m, measure) for c in cards for m in months]
    out: dict[str, dict[str, float | None]] = {c: {} for c in cards}
    for start in range(0, len(coords), CHUNK):
        chunk = coords[start : start + CHUNK]
        values = service.cells.get_values(
            CARD_DEMAND, [",".join(c) for c in chunk], dimensions=dims
        )
        for (_, card, month, _), value in zip(chunk, values, strict=True):
            out[card][month] = None if value in (None, "") or value == 0 else float(value)
    return out


def read_bounds(service: TM1Service, version: str, cards: list[str], months: list[str]):
    return (
        read_measure(service, version, cards, months, DEMAND),
        read_measure(service, version, cards, months, LOWER),
        read_measure(service, version, cards, months, UPPER),
    )


def read_provenance(service: TM1Service, version: str, cards: list[str], months: list[str]):
    return read_measure(service, version, cards, months, PROVENANCE)


def write_cells(service: TM1Service, cube: str, cells: list[tuple[tuple[str, ...], float]]) -> int:
    """Overwrite individual leaf cells. Never clears anything."""
    dims = service.cubes.get_dimension_names(cube)
    written = 0
    for start in range(0, len(cells), CHUNK):
        batch = {c: v for c, v in cells[start : start + CHUNK] if v != 0}
        if batch:
            service.cells.write_values(cube, batch, dimensions=dims)
            written += len(batch)
    return written


def metric_cells(
    version: str, card: str, points: list[Point]
) -> list[tuple[tuple[str, ...], float]]:
    return [((version, card, name), round(value, 6)) for name, value in metrics(points).items()]


def ensure_views(
    service: TM1Service, views: list[ViewDef], prefix: str = "CO_Fcst_"
) -> list[tuple[str, str]]:
    """Create or replace project views by name. Returns (action, view) pairs.

    Every name must start with `prefix`; callers pass their own phase prefix (e.g. `CO_Dash_`).
    """
    if not prefix.startswith("CO_") or len(prefix) <= len("CO_"):
        raise ValueError("The view prefix must be a project prefix such as CO_Fcst_.")
    done: list[tuple[str, str]] = []
    for view in views:
        if not view.name.startswith(prefix):
            raise ValueError(f"Only {prefix} views may be written.")
        exists = service.views.exists(view.cube, view.name, private=False)
        mdx_view = MDXView(view.cube, view.name, view.mdx)
        if exists:
            service.views.update(mdx_view, private=False)
            done.append(("updated", f"{view.cube}/{view.name}"))
        else:
            service.views.create(mdx_view, private=False)
            done.append(("created", f"{view.cube}/{view.name}"))
    return done
