"""Phase 3 tests: model structure, rules, loaders, deployment planning and the Python reference.

No test here contacts a server. `apply_plan` is exercised with a fake service so the write gate and
the never-delete guarantees are checked without any network.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from co_pa import pricing
from co_pa.config import Secret, Settings
from co_pa.deploy import (
    BLOCKED,
    CREATE_CUBE,
    CREATE_DIMENSION,
    CREATE_PROCESS,
    EXTEND_DIMENSION,
    SET_RULES,
    ExistingDimension,
    ExistingState,
    apply_plan,
    attribute_cells,
    build_dimension,
    plan_deployment,
    record_plan,
)
from co_pa.deploy_safety import Manifest
from co_pa.errors import ConfigError, DeploymentBlockedError
from co_pa.loader import build_loads, validate_loads
from co_pa.model_defs import (
    MAX_LAG,
    PROJECT_ROOT,
    build_time_dimension,
    load_model,
    validate_model,
)
from co_pa.reference import (
    CardParams,
    balance_gap,
    receipts_by_month,
    simulate_card,
    tier_price,
)
from co_pa.rules_check import ModelView, check_rule_text, norm, rule_references

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def model():
    return load_model()


@pytest.fixture(scope="module")
def view(model):
    return ModelView(
        model.cube_dimension_map(),
        {n: {norm(e) for e in d.elements} for n, d in model.dimensions.items()},
        {n: {norm(a) for a in d.attributes} for n, d in model.dimensions.items()},
    )


# ---- structure -----------------------------------------------------------------------------


def test_thirteen_cubes_with_documented_matrix(model):
    assert len(model.cubes) == 13
    doc = (ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| (\d+) \| (CO_\w+) \| ([^|]+) \|", doc, re.MULTILINE)
    assert len(rows) == 13
    for _, cube, dims in rows:
        assert [d.strip() for d in dims.split(",")] == model.cubes[cube].dimensions, cube


def test_model_is_structurally_valid(model):
    assert validate_model(model) == []


def test_every_project_object_is_prefixed(model):
    names = [*model.dimensions, *model.cubes, *model.processes]
    assert names and all(n.startswith("CO_") for n in names)


def test_card_dimension_matches_config(model):
    assert model.dimensions["CO_Card_Type"].leaves == model.config["cards"]


def test_no_commas_in_element_names(model):
    # validate_model.py joins coordinates with commas
    for dim in model.dimensions.values():
        assert not [e for e in dim.elements if "," in e], dim.name


def test_dimension_membership_matches_config(model):
    cfg = model.config
    assert model.dimensions["CO_Supplier"].leaves == list(cfg["suppliers"])
    assert model.dimensions["CO_Procurement_Strategy"].leaves == list(cfg["strategies"])
    assert model.dimensions["CO_Demand_Scenario"].leaves == list(cfg["demand_scenarios"])
    assert model.dimensions["CO_Demand_Driver"].leaves == cfg["driver_reasons"]


def test_strategy_allocation_scenarios_exist(model):
    strategy = model.dimensions["CO_Procurement_Strategy"]
    scenarios = set(model.dimensions["CO_Allocation_Scenario"].leaves)
    for values in strategy.attribute_values.values():
        assert values["Allocation Scenario"] in scenarios


# ---- time dimension ------------------------------------------------------------------------


def test_time_dimension_shape(model):
    t = model.dimensions["CO_Time"]
    assert len(t.leaves) == 168
    assert t.leaves[0] == "2019-01" and t.leaves[-1] == "2032-12"
    assert len(t.consolidations["All Periods"]) == 14
    horizon = [m for m in t.leaves if t.attribute_values[m]["Is Horizon"] == 1]
    assert len(horizon) == 96 and horizon[0] == "2025-01"
    assert t.attribute_values["All Periods"]["Horizon Months"] == 96


def test_time_lags_walk_back_one_month_each(model):
    t = model.dimensions["CO_Time"]
    assert t.attribute_values["2025-01"]["Lag 1"] == "2024-12"
    assert t.attribute_values["2025-03"]["Lag 2"] == "2025-01"
    assert t.attribute_values["2019-01"]["Lag 1"] == ""
    assert t.attribute_values["2025-05"]["Lag 0"] == "2025-05"
    assert MAX_LAG >= max(int(v) for v in model.config["lead_time_months"]["Supplier A"].values())


def test_lead_times_fit_the_lag_attributes(model):
    for card_leads in model.config["lead_time_months"].values():
        assert max(card_leads.values()) <= MAX_LAG


def test_horizon_attributes_are_consistent(model):
    t = model.dimensions["CO_Time"]
    for month in t.leaves:
        a = t.attribute_values[month]
        assert a["Is History"] + a["Is Horizon"] == 1
        assert (a["Horizon Index"] > 0) == (a["Is Horizon"] == 1)
    year = t.attribute_values["Y2025"]
    assert year["First Month"] == "2025-01" and year["Last Month"] == "2025-12"
    assert t.attribute_values["Y2024"]["Horizon Months"] == 0


def test_non_calendar_contract_year_is_refused(model):
    cfg = dict(model.config, contract_year_start_month=4)
    with pytest.raises(ConfigError):
        build_time_dimension(cfg)


def test_horizon_must_follow_history(model):
    with pytest.raises(ConfigError):
        build_time_dimension(dict(model.config, horizon_start="2026-01"))


# ---- rules ---------------------------------------------------------------------------------


def test_rule_files_exist_only_for_calculation_cubes(model):
    with_rules = {c.name for c in model.cubes.values() if c.rules}
    assert with_rules == {
        "CO_Supplier_Allocation",
        "CO_Procurement_Orders",
        "CO_Inventory_Planning",
        "CO_Procurement_Cost",
        "CO_Scenario_Summary",
    }
    for path in (ROOT / "model" / "rules").glob("*.rux"):
        assert path.stem in model.cubes, f"{path.name} matches no cube"


def test_rules_pass_static_checks(model, view):
    for cube in model.cubes.values():
        if cube.rules:
            assert check_rule_text(cube.name, cube.rules, view) == [], cube.name


def test_rules_contain_no_years_or_skipcheck(model):
    for cube in model.cubes.values():
        code = "\n".join(line.split("#", 1)[0] for line in cube.rules.splitlines())
        assert not re.search(r"(?<![\w.])(19|20)\d{2}(?![\w.])", code), cube.name
        assert "SKIPCHECK" not in code.upper(), cube.name


def test_every_rule_target_references_only_project_cubes(model):
    for cube in model.cubes.values():
        assert rule_references(cube.rules) <= set(model.cubes), cube.name


def test_checker_catches_wrong_dimension_order(model, view):
    bad = (
        "['Receipts'] = N: DB('CO_Card_Demand', 'Approved Forecast', "
        "!CO_Time, !CO_Card_Type, 'Demand Volume');"
    )
    problems = check_rule_text("CO_Inventory_Planning", bad, view)
    assert any("expected !CO_Card_Type" in p for p in problems)


def test_checker_catches_wrong_argument_count(model, view):
    bad = "['Receipts'] = N: DB('CO_Card_Demand', 'Approved Forecast', !CO_Card_Type, !CO_Time);"
    assert any("arguments" in p for p in check_rule_text("CO_Inventory_Planning", bad, view))


def test_checker_catches_unknown_member_year_and_skipcheck(model, view):
    bad = (
        "SKIPCHECK;\n['Receipts'] = N: DB('CO_Card_Demand', 'Nonexistent', !CO_Card_Type, "
        "'2025-01', 'Demand Volume');"
    )
    problems = check_rule_text("CO_Inventory_Planning", bad, view)
    assert any("SKIPCHECK" in p for p in problems)
    assert any("not an element of CO_Version" in p for p in problems)
    assert any("hardcoded year" in p or "2025" in p for p in problems)


def test_checker_catches_variable_not_in_cube_and_unknown_attribute(model, view):
    bad = "['Receipts'] = N: ATTRN('CO_Time', !CO_Time, 'No Such Attribute') + !CO_Supplier;"
    problems = check_rule_text("CO_Inventory_Planning", bad, view)
    assert any("!CO_Supplier is not a dimension" in p for p in problems)
    assert any("No Such Attribute" in p for p in problems)


def test_checker_catches_unknown_measure_area(model, view):
    bad = "['Not A Measure'] = N: 1;"
    assert any("not an element" in p for p in check_rule_text("CO_Inventory_Planning", bad, view))


def test_cross_cube_reference_table_is_in_the_architecture_doc(model):
    doc = (ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    assert "Cross-cube reference table" in doc
    for cube in model.cubes.values():
        for target in rule_references(cube.rules) - {cube.name}:
            assert target in doc, f"{cube.name} -> {target} is not documented"


# ---- loaders -------------------------------------------------------------------------------


def test_all_loads_validate_against_the_model(model):
    loads = build_loads(model)
    assert validate_loads(model, loads) == []
    counts = {load.cube: load.count for load in loads}
    assert counts["CO_Card_Demand"] == 288 * 2
    assert counts["CO_Demand_Drivers"] == 864
    assert counts["CO_Supplier_Pricing"] == 50 * 2
    assert counts["CO_Supply_Parameters"] == 8 * 5
    assert counts["CO_Inventory_Parameters"] == 4 * 6
    assert counts["CO_Scenario_Assumptions"] == 3 * 4
    assert counts["CO_Strategy_Parameters"] == 10


def test_scheduled_receipts_are_loaded_to_every_combination(model):
    loads = {load.cube: load for load in build_loads(model)}
    rows = len((ROOT / "data/synthetic/scheduled_receipts.csv").read_text().splitlines()) - 1
    assert loads["CO_Procurement_Orders"].count == rows * 3 * 3 * 7


def test_no_demand_loaded_after_history(model):
    loads = {load.cube: load for load in build_loads(model)}
    for coordinate, _ in loads["CO_Card_Demand"].cells:
        assert coordinate[0] == "Historical Actual" and coordinate[2] <= "2024-12"
    for coordinate, _ in loads["CO_Demand_Drivers"].cells:
        assert coordinate[3] <= "2024-12"


def test_validate_loads_catches_bad_member_and_duplicates(model):
    from co_pa.loader import CubeLoad

    bad = CubeLoad(
        "CO_Card_Demand",
        [
            (("Historical Actual", "PVC Plastik", "2019-01", "Demand Volume"), 1.0),
            (("Historical Actual", "PVC Plastic", "2019-01", "Demand Volume"), 1.0),
            (("Historical Actual", "PVC Plastic", "2019-01", "Demand Volume"), 2.0),
        ],
    )
    problems = validate_loads(model, [bad])
    assert any("PVC Plastik" in p for p in problems)
    assert any("duplicate" in p for p in problems)


def test_pricing_loaded_with_tier_order_matches_tier_lookup(model):
    loads = {load.cube: dict(load.cells) for load in build_loads(model)}
    tiers = pricing.load_tiers(ROOT / "data/reference/Supplier_Pricing_Final.csv")
    cells = loads["CO_Supplier_Pricing"]
    for supplier, card in {(r.supplier, r.card) for r in tiers.itertuples()}:
        pairs = [
            (
                cells[(supplier, card, f"Tier {i}", "Order Threshold")],
                cells[(supplier, card, f"Tier {i}", "Unit Cost")],
            )
            for i in range(1, 8)
            if (supplier, card, f"Tier {i}", "Order Threshold") in cells
        ]
        for volume in (0, 99_999, 100_000, 750_000, 3_000_000, 10**9):
            assert tier_price(volume, pairs) == pricing.unit_price(tiers, supplier, card, volume)


# ---- reference calculation -----------------------------------------------------------------


def test_reference_tier_price_matches_fixture():
    tiers = pricing.load_tiers(ROOT / "data/reference/Supplier_Pricing_Final.csv")
    fixture = json.loads((ROOT / "tests/fixtures/pricing_expected.json").read_text())
    for case in fixture["cases"]:
        group = tiers[(tiers.supplier == case["supplier"]) & (tiers.card == case["card"])]
        pairs = list(zip(group.threshold, group.unit_cost, strict=True))
        assert tier_price(case["annual_volume"], pairs) == pytest.approx(case["unit_price"])


def test_reference_zero_threshold_tier_is_ignored():
    assert tier_price(500, [(100, 5.0), (400, 4.0), (0, 1.0)]) == 4.0
    assert tier_price(10, [(100, 5.0), (400, 4.0)]) == 5.0


def test_reference_receipts_use_lead_time_and_scheduled():
    orders = [10.0, 20.0, 30.0, 40.0]
    assert receipts_by_month(orders, 2, [5.0, 6.0], 4) == [5.0, 6.0, 10.0, 20.0]
    assert receipts_by_month(orders, 0, [], 4) == orders


def test_reference_balance_hand_calculated_two_months():
    params = CardParams(100.0, 2.0, 0.12, 0.10, 3.0)
    out = simulate_card([150.0, 50.0], [20.0, 100.0], params)
    first, second = out
    # month 1: available 120, requirement 150, fulfilled 120, nothing left, backorder 30
    assert first.demand_fulfilled == 120 and first.ending_inventory == 0
    assert first.ending_backorder == 30 and first.obsolescence_quantity == 0
    assert first.holding_cost == pytest.approx((100 + 0) / 2 * 2.0 * 0.12 / 12)
    assert first.shortage_cost == 90
    # month 2: available 100, requirement 50 + 30 = 80, fulfilled 80, 20 left, 10% written off
    assert second.demand_fulfilled == 80 and second.beginning_backorder == 30
    assert second.obsolescence_quantity == pytest.approx(2.0)
    assert second.ending_inventory == pytest.approx(18.0)
    assert second.ending_backorder == 0
    assert second.obsolescence_cost == pytest.approx(4.0)


def test_reference_balance_always_reconciles():
    params = CardParams(500.0, 1.0, 0.1, 0.003, 0.5)
    demand = [300.0, 900.0, 0.0, 450.0, 1200.0, 100.0]
    receipts = [0.0, 400.0, 400.0, 0.0, 300.0, 1500.0]
    for month in simulate_card(demand, receipts, params):
        assert balance_gap(month) == pytest.approx(0.0, abs=1e-9)
        assert month.ending_inventory >= 0 and month.ending_backorder >= 0


def test_reference_zero_demand_keeps_stock_and_only_obsoletes():
    out = simulate_card([0.0, 0.0], [0.0, 0.0], CardParams(100.0, 1.0, 0.1, 0.01, 1.0))
    assert out[0].demand_fulfilled == 0 and out[0].ending_inventory == pytest.approx(99.0)
    assert out[1].ending_inventory == pytest.approx(98.01)


# ---- deployment planning and safety --------------------------------------------------------


def _settings(approved=None, database="PA101"):
    return Settings(
        base_url="https://h.planninganalytics.saas.ibm.com/api/T/v0/tm1/PA101/",
        database=database,
        user="apikey",
        api_key=Secret("k"),
        approved_target_database=approved,
    )


def test_plan_against_empty_database_creates_everything(model):
    plan = plan_deployment(model, ExistingState(), Manifest("PA101"))
    assert plan.count(CREATE_DIMENSION) == len(model.dimensions)
    assert plan.count(CREATE_CUBE) == 13
    assert plan.count(SET_RULES) == 5
    assert plan.count(CREATE_PROCESS) == 1
    assert not plan.blocked
    assert all(a.name.startswith("CO_") for a in plan.actions)


def _existing_everything(model):
    state = ExistingState()
    for dim in model.dimensions.values():
        state.dimensions[dim.name] = ExistingDimension(
            {norm(e) for e in dim.elements}, {norm(a) for a in dim.attributes}
        )
    for cube in model.cubes.values():
        state.cubes[cube.name] = list(cube.dimensions)
        state.cube_rules[cube.name] = cube.rules
    for proc in model.processes.values():
        state.processes[proc.name] = proc.prolog
    return state


def _deployed_manifest(model):
    manifest = Manifest("PA101")
    for name in model.dimensions:
        manifest.mark_deployed("dimension", name)
    for name in model.cubes:
        manifest.mark_deployed("cube", name)
    for name in model.processes:
        manifest.mark_deployed("process", name)
    return manifest


def test_plan_is_idempotent_when_everything_exists_and_is_owned(model):
    plan = plan_deployment(model, _existing_everything(model), _deployed_manifest(model))
    assert plan.actions == []
    assert len(plan.unchanged) == len(model.dimensions) + len(model.cubes) + len(model.processes)


def test_server_generated_statements_header_is_not_a_process_change(model):
    existing = _existing_everything(model)
    header = "#****Begin: Generated Statements***\r\n#****End: Generated Statements****\r\n"
    for name, prolog in list(existing.processes.items()):
        existing.processes[name] = header + prolog
    plan = plan_deployment(model, existing, _deployed_manifest(model))
    assert plan.actions == []


def test_changed_process_code_is_still_replanned(model):
    existing = _existing_everything(model)
    for name in existing.processes:
        existing.processes[name] += "\nProcessError;"
    plan = plan_deployment(model, existing, _deployed_manifest(model))
    assert [a.kind for a in plan.actions] == ["update_process"] * len(model.processes)


def test_existing_co_object_not_in_manifest_blocks_instead_of_being_adopted(model):
    plan = plan_deployment(model, _existing_everything(model), Manifest("PA101"))
    assert plan.writes == []
    assert len(plan.blocked) == len(model.dimensions) + len(model.cubes) + len(model.processes)


def test_planned_only_manifest_entries_do_not_count_as_ownership(model):
    manifest = Manifest("PA101")
    plan = plan_deployment(model, ExistingState(), manifest)
    record_plan(manifest, plan)
    assert manifest.owns("cube", "CO_Card_Demand")
    assert not manifest.is_deployed("cube", "CO_Card_Demand")
    again = plan_deployment(model, _existing_everything(model), manifest)
    assert again.writes == [] and again.blocked


def test_missing_element_extends_owned_dimension_without_removal(model):
    state = _existing_everything(model)
    state.dimensions["CO_Version"].elements.discard(norm("Manual Plan"))
    plan = plan_deployment(model, state, _deployed_manifest(model))
    assert [a.kind for a in plan.actions] == [EXTEND_DIMENSION]
    assert "nothing is removed" in plan.actions[0].detail


def test_extra_server_elements_are_left_alone(model):
    state = _existing_everything(model)
    state.dimensions["CO_Version"].elements.add("somethingelse")
    plan = plan_deployment(model, state, _deployed_manifest(model))
    assert plan.actions == []


def test_cube_with_different_dimensions_is_blocked_not_rebuilt(model):
    state = _existing_everything(model)
    state.cubes["CO_Card_Demand"] = ["CO_Version", "CO_Time", "CO_Card_Type", "CO_Demand_Measure"]
    plan = plan_deployment(model, state, _deployed_manifest(model))
    assert [a.kind for a in plan.actions] == [BLOCKED]


def test_changed_rules_are_replanned_only_for_owned_cubes(model):
    state = _existing_everything(model)
    state.cube_rules["CO_Procurement_Cost"] = "different;"
    plan = plan_deployment(model, state, _deployed_manifest(model))
    assert [(a.kind, a.name) for a in plan.actions] == [(SET_RULES, "CO_Procurement_Cost")]
    blocked = plan_deployment(model, state, Manifest("PA101"))
    assert not any(a.kind == SET_RULES for a in blocked.actions)


class _Recorder:
    """Stands in for TM1Service; records every call so tests can prove what was (not) done."""

    def __init__(self, rule_errors=None):
        self.calls: list[str] = []
        self.rule_errors = rule_errors or []
        outer = self

        class Dimensions:
            def create(self, dim):
                outer.calls.append(f"dimensions.create {dim.name}")

            def delete(self, *a, **k):  # pragma: no cover - must never be called
                outer.calls.append("dimensions.delete")

        class Cubes:
            def create(self, cube):
                outer.calls.append(f"cubes.create {cube.name}")

            def update(self, cube):
                outer.calls.append(f"cubes.update {cube.name}")

            def check_rules(self, name, rules=None):
                outer.calls.append(f"cubes.check_rules {name}")
                return outer.rule_errors

            def delete(self, *a, **k):  # pragma: no cover - must never be called
                outer.calls.append("cubes.delete")

        class Processes:
            def update_or_create(self, proc):
                outer.calls.append(f"processes.update_or_create {proc.name}")

            def compile(self, name):
                outer.calls.append(f"processes.compile {name}")
                return []

            def execute(self, *a, **k):  # pragma: no cover - must never be called
                outer.calls.append("processes.execute")

        class Cells:
            def write_values(self, cube, cells, dimensions=None):
                outer.calls.append(f"cells.write {cube}")

        self.dimensions, self.cubes, self.processes, self.cells = (
            Dimensions(),
            Cubes(),
            Processes(),
            Cells(),
        )


def test_apply_is_blocked_without_approved_target(model):
    manifest = Manifest("PA101")
    plan = plan_deployment(model, ExistingState(), manifest)
    record_plan(manifest, plan)
    service = _Recorder()
    with pytest.raises(DeploymentBlockedError):
        apply_plan(service, _settings(approved=None), model, plan, manifest)
    with pytest.raises(DeploymentBlockedError):
        apply_plan(service, _settings(approved="OTHER"), model, plan, manifest)
    assert service.calls == []


def test_apply_is_blocked_when_any_object_is_blocked(model):
    plan = plan_deployment(model, _existing_everything(model), Manifest("PA101"))
    service = _Recorder()
    with pytest.raises(DeploymentBlockedError):
        apply_plan(service, _settings(approved="PA101"), model, plan, Manifest("PA101"))
    assert service.calls == []


def test_apply_refuses_objects_missing_from_manifest(model):
    manifest = Manifest("PA101")
    plan = plan_deployment(model, ExistingState(), manifest)  # never recorded
    service = _Recorder()
    with pytest.raises(DeploymentBlockedError):
        apply_plan(service, _settings(approved="PA101"), model, plan, manifest)
    assert service.calls == []


def test_apply_creates_in_dependency_order_and_never_deletes_or_runs(model):
    manifest = Manifest("PA101")
    plan = plan_deployment(model, ExistingState(), manifest)
    record_plan(manifest, plan)
    service = _Recorder()
    steps: list[str] = []
    apply_plan(service, _settings(approved="PA101"), model, plan, manifest, steps.append)
    kinds = [c.split()[0] for c in service.calls]
    assert kinds.index("cubes.create") > max(
        i for i, k in enumerate(kinds) if k == "dimensions.create"
    )
    assert kinds.index("cubes.update") > max(i for i, k in enumerate(kinds) if k == "cubes.create")
    assert not any("delete" in c or "execute" in c for c in service.calls)
    assert "processes.compile CO_Clear_Order_Slice" in service.calls
    assert len(steps) == len(plan.writes)
    assert all(manifest.is_deployed(e.object_type, e.name) for e in manifest.entries)


def test_rules_are_checked_before_being_applied_and_rejected_rules_are_not_set(model):
    manifest = Manifest("PA101")
    plan = plan_deployment(model, ExistingState(), manifest)
    record_plan(manifest, plan)
    service = _Recorder(rule_errors=[{"Message": "syntax"}])
    with pytest.raises(DeploymentBlockedError):
        apply_plan(service, _settings(approved="PA101"), model, plan, manifest)
    assert not any(c.startswith("cubes.update") for c in service.calls)
    assert any(c.startswith("cubes.check_rules") for c in service.calls)


def test_dimension_objects_carry_leaves_edges_and_attributes(model):
    dim = build_dimension(model.dimensions["CO_Card_Type"])
    hierarchy = dim.default_hierarchy
    assert len(hierarchy.elements) == 7
    assert ("Metal", "13g Metal") in hierarchy.edges
    time = model.dimensions["CO_Time"]
    cells = attribute_cells(time)
    assert cells[("2025-01", "Lag 1")] == "2024-12"
    assert ("2019-01", "Lag 1") not in cells  # blank attribute values are never written
    assert ("2025-01", "Is History") not in cells  # numeric 0 is the default and is skipped
    assert cells[("2025-01", "Is Horizon")] == 1


def test_clear_process_is_scoped_to_one_cube_and_measure(model):
    proc = model.processes["CO_Clear_Order_Slice"]
    code = proc.prolog
    assert "'CO_Procurement_Orders'" in code and "[Order Quantity]" in code
    assert "Scheduled Receipt Quantity" not in code
    assert "ViewZeroOut" in code
    cube_names = set(re.findall(r"'(CO_\w+)'", code))
    assert "CO_Procurement_Orders" in cube_names
    forbidden = {n for n in model.cubes if n != "CO_Procurement_Orders"} & cube_names
    assert not forbidden


def test_no_secrets_or_unsafe_flags_in_new_code():
    for rel in ("src/co_pa", "scripts"):
        for path in (ROOT / rel).glob("*.py"):
            text = path.read_text(encoding="utf-8")
            assert "verify=False" not in text, path.name
            assert "PA_API_KEY=" not in text, path.name
    assert PROJECT_ROOT == ROOT
