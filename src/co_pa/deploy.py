"""Plan and apply the deployment of the project's model objects.

`plan_deployment` is pure: it compares the model definition with what already exists and returns
actions. `apply_plan` is the only code here that writes, and it only runs behind
`check_write_allowed`. Rules enforced:

- only `CO_` objects are ever named
- nothing is deleted, and elements are only ever added
- an existing `CO_` object is only changed when the manifest says this project deployed it;
  any other existing `CO_` object blocks deployment instead of being adopted
- a cube that exists with different dimensions is never rebuilt
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from TM1py import Cube, Dimension, Element, ElementAttribute, Hierarchy, Process, TM1Service

from .config import Settings
from .connection import CO_PREFIX
from .deploy_safety import Manifest, check_write_allowed
from .errors import DeploymentBlockedError
from .model_defs import DimensionDef, ModelDef, ProcessDef

log = logging.getLogger("co_pa")

CREATE_DIMENSION = "create_dimension"
EXTEND_DIMENSION = "extend_dimension"
CREATE_CUBE = "create_cube"
SET_RULES = "set_rules"
CREATE_PROCESS = "create_process"
UPDATE_PROCESS = "update_process"
BLOCKED = "blocked"
ATTRIBUTE_BATCH = 1000


def norm(name: str) -> str:
    return name.replace(" ", "").lower()


@dataclass
class ExistingDimension:
    elements: set[str] = field(default_factory=set)  # normalised
    attributes: set[str] = field(default_factory=set)  # normalised


@dataclass
class ExistingState:
    """What is on the server, restricted to names that start with CO_ (read-only snapshot)."""

    dimensions: dict[str, ExistingDimension] = field(default_factory=dict)
    cubes: dict[str, list[str]] = field(default_factory=dict)
    cube_rules: dict[str, str] = field(default_factory=dict)
    processes: dict[str, str] = field(default_factory=dict)  # name -> prolog text


@dataclass(frozen=True)
class Action:
    kind: str
    object_type: str
    name: str
    detail: str = ""


@dataclass
class Plan:
    actions: list[Action] = field(default_factory=list)
    unchanged: list[tuple[str, str]] = field(default_factory=list)

    @property
    def blocked(self) -> list[Action]:
        return [a for a in self.actions if a.kind == BLOCKED]

    @property
    def writes(self) -> list[Action]:
        return [a for a in self.actions if a.kind != BLOCKED]

    def count(self, kind: str) -> int:
        return sum(1 for a in self.actions if a.kind == kind)


def _same_text(a: str, b: str) -> bool:
    return "".join(a.split()) == "".join(b.split())


_GENERATED_BLOCK = re.compile(
    r"#\*\*\*\*Begin: Generated Statements.*?#\*\*\*\*End: Generated Statements\*\*\*\*", re.S
)


def _strip_generated(code: str) -> str:
    """Drop the header the server adds to stored TI code, so it is not seen as a change."""
    return _GENERATED_BLOCK.sub("", code)


def _ensure_owned(manifest: Manifest, existing_name: str, object_type: str, plan: Plan) -> bool:
    """An existing CO_ object may only be changed if this project deployed it."""
    if manifest.is_deployed(object_type, existing_name):
        return True
    plan.actions.append(
        Action(
            BLOCKED,
            object_type,
            existing_name,
            "already exists but is not recorded as deployed by this project; it will not be "
            "modified or adopted",
        )
    )
    return False


def plan_deployment(model: ModelDef, existing: ExistingState, manifest: Manifest) -> Plan:
    plan = Plan()

    for dim in model.dimensions.values():
        found = existing.dimensions.get(dim.name)
        if found is None:
            plan.actions.append(
                Action(
                    CREATE_DIMENSION,
                    "dimension",
                    dim.name,
                    f"{len(dim.leaves)} leaves, {len(dim.consolidations)} consolidations, "
                    f"{len(dim.attributes)} attributes",
                )
            )
            continue
        if not _ensure_owned(manifest, dim.name, "dimension", plan):
            continue
        missing = [e for e in dim.elements if norm(e) not in found.elements]
        missing_attrs = [a for a in dim.attributes if norm(a) not in found.attributes]
        if missing or missing_attrs:
            plan.actions.append(
                Action(
                    EXTEND_DIMENSION,
                    "dimension",
                    dim.name,
                    f"add {len(missing)} element(s) and {len(missing_attrs)} attribute(s); "
                    "nothing is removed",
                )
            )
        else:
            plan.unchanged.append(("dimension", dim.name))

    for cube in model.cubes.values():
        found_dims = existing.cubes.get(cube.name)
        if found_dims is None:
            plan.actions.append(
                Action(CREATE_CUBE, "cube", cube.name, f"{len(cube.dimensions)} dimensions")
            )
            if cube.rules:
                plan.actions.append(Action(SET_RULES, "rule", cube.name, "new rules"))
            continue
        if not _ensure_owned(manifest, cube.name, "cube", plan):
            continue
        if [norm(d) for d in found_dims] != [norm(d) for d in cube.dimensions]:
            plan.actions.append(
                Action(
                    BLOCKED,
                    "cube",
                    cube.name,
                    "exists with different dimensions; it will not be rebuilt automatically",
                )
            )
            continue
        if cube.rules and not _same_text(existing.cube_rules.get(cube.name, ""), cube.rules):
            plan.actions.append(Action(SET_RULES, "rule", cube.name, "rules differ"))
        else:
            plan.unchanged.append(("cube", cube.name))

    for proc in model.processes.values():
        if proc.name not in existing.processes:
            plan.actions.append(Action(CREATE_PROCESS, "process", proc.name, "created, never run"))
        elif _ensure_owned(manifest, proc.name, "process", plan):
            if _same_text(_strip_generated(existing.processes[proc.name]), proc.prolog):
                plan.unchanged.append(("process", proc.name))
            else:
                plan.actions.append(Action(UPDATE_PROCESS, "process", proc.name, "code differs"))
    return plan


def record_plan(manifest: Manifest, plan: Plan) -> None:
    """Record planned objects. Blocked objects are never recorded."""
    for action in plan.writes:
        manifest.add(action.object_type, action.name)


def read_existing(service: TM1Service, model: ModelDef) -> ExistingState:
    """Read-only snapshot of the CO_ objects the model would touch."""
    state = ExistingState()
    dim_names = {n.lower(): n for n in service.dimensions.get_all_names(skip_control_dims=True)}
    for dim in model.dimensions.values():
        actual = dim_names.get(dim.name.lower())
        if actual is None:
            continue
        elements = service.elements.get_element_names(actual, actual)
        attrs = service.elements.get_element_attribute_names(actual, actual)
        state.dimensions[dim.name] = ExistingDimension(
            {norm(e) for e in elements}, {norm(a) for a in attrs}
        )
    cube_names = {n.lower(): n for n in service.cubes.get_all_names(skip_control_cubes=True)}
    for cube in model.cubes.values():
        actual = cube_names.get(cube.name.lower())
        if actual is None:
            continue
        obj = service.cubes.get(actual)
        state.cubes[cube.name] = list(obj.dimensions)
        state.cube_rules[cube.name] = obj.rules.text if obj.has_rules else ""
    process_names = {
        n.lower(): n for n in service.processes.get_all_names(skip_control_processes=True)
    }
    for proc in model.processes.values():
        actual = process_names.get(proc.name.lower())
        if actual is not None:
            state.processes[proc.name] = service.processes.get(actual).prolog_procedure
    return state


def _element_type(dim: DimensionDef, element: str) -> str:
    if element in dim.consolidations:
        return "Consolidated"
    return "String" if element in dim.string_leaves else "Numeric"


def build_dimension(dim: DimensionDef) -> Dimension:
    hierarchy = Hierarchy(
        name=dim.name,
        dimension_name=dim.name,
        elements=[Element(e, _element_type(dim, e)) for e in dim.elements],
        element_attributes=[ElementAttribute(n, t) for n, t in dim.attributes.items()],
        edges={edge: 1 for edge in dim.edges},
    )
    return Dimension(dim.name, [hierarchy])


def build_process(proc: ProcessDef) -> Process:
    process = Process(name=proc.name, prolog_procedure=proc.prolog, epilog_procedure=proc.epilog)
    for p in proc.parameters:
        process.add_parameter(p["name"], p["prompt"], p["value"])
    return process


def attribute_cells(dim: DimensionDef) -> dict[tuple[str, str], str | float]:
    cells: dict[tuple[str, str], str | float] = {}
    for element, values in dim.attribute_values.items():
        for attribute, value in values.items():
            # Blank text and numeric 0 are the defaults, and write_values would send 0 as "".
            if value == "" or (not isinstance(value, str) and value == 0):
                continue
            cells[(element, attribute)] = value
    return cells


def _write_attributes(service: TM1Service, dim: DimensionDef) -> None:
    cells = attribute_cells(dim)
    cube = f"}}ElementAttributes_{dim.name}"
    items = list(cells.items())
    for start in range(0, len(items), ATTRIBUTE_BATCH):
        service.cells.write_values(
            cube, dict(items[start : start + ATTRIBUTE_BATCH]), dimensions=[dim.name, cube]
        )


def apply_plan(
    service: TM1Service,
    settings: Settings,
    model: ModelDef,
    plan: Plan,
    manifest: Manifest,
    on_step: Callable[[str], None] = lambda _line: None,
) -> None:
    """Write the plan. `on_step` runs after each object so the caller can save the manifest."""
    check_write_allowed(settings, dry_run=False)
    if plan.blocked:
        raise DeploymentBlockedError(
            f"{len(plan.blocked)} object(s) block deployment; nothing was written. "
            "Review the dry-run report."
        )
    for action in plan.writes:
        if not action.name.startswith(CO_PREFIX) or not manifest.owns(
            action.object_type, action.name
        ):
            raise DeploymentBlockedError(
                f"{action.object_type} {action.name!r} is not in the manifest."
            )

    for action in plan.actions:
        if action.kind == CREATE_DIMENSION:
            dim = model.dimensions[action.name]
            service.dimensions.create(build_dimension(dim))
            _write_attributes(service, dim)
            manifest.mark_deployed("dimension", dim.name)
            on_step(f"created dimension {dim.name}")
        elif action.kind == EXTEND_DIMENSION:
            dim = model.dimensions[action.name]
            _extend_dimension(service, dim)
            manifest.mark_deployed("dimension", dim.name)
            on_step(f"extended dimension {dim.name} (additions only)")

    for action in plan.actions:
        if action.kind == CREATE_CUBE:
            cube = model.cubes[action.name]
            service.cubes.create(Cube(cube.name, cube.dimensions))
            manifest.mark_deployed("cube", cube.name)
            on_step(f"created cube {cube.name}")

    for action in plan.actions:
        if action.kind == SET_RULES:
            cube = model.cubes[action.name]
            errors = service.cubes.check_rules(cube.name, cube.rules)
            if errors:
                raise DeploymentBlockedError(
                    f"The server rejected the rules for {cube.name} ({len(errors)} error(s)). "
                    "Rules were not applied; run with --verbose to see the server's messages."
                )
            service.cubes.update(Cube(cube.name, cube.dimensions, rules=cube.rules))
            manifest.mark_deployed("rule", cube.name)
            on_step(f"set rules on {cube.name} (checked first)")

    for action in plan.actions:
        if action.kind in (CREATE_PROCESS, UPDATE_PROCESS):
            proc = model.processes[action.name]
            service.processes.update_or_create(build_process(proc))
            errors = service.processes.compile(proc.name)
            if errors:
                raise DeploymentBlockedError(
                    f"Process {proc.name} did not compile ({len(errors)} error(s))."
                )
            manifest.mark_deployed("process", proc.name)
            on_step(f"created process {proc.name} (compiled, not run)")


def _extend_dimension(service: TM1Service, dim: DimensionDef) -> None:
    existing = {norm(e) for e in service.elements.get_element_names(dim.name, dim.name)}
    new = [e for e in dim.elements if norm(e) not in existing]
    if new:
        service.elements.add_elements(
            dim.name, dim.name, [Element(e, _element_type(dim, e)) for e in new]
        )
    attrs = {norm(a) for a in service.elements.get_element_attribute_names(dim.name, dim.name)}
    new_attrs = [ElementAttribute(n, t) for n, t in dim.attributes.items() if norm(n) not in attrs]
    if new_attrs:
        service.elements.add_element_attributes(dim.name, dim.name, new_attrs)
    new_set = {norm(e) for e in new}
    edges = {(p, c): 1 for p, c in dim.edges if norm(p) in new_set or norm(c) in new_set}
    if edges:
        service.elements.add_edges(dim.name, dim.name, edges)
    _write_attributes(service, dim)
