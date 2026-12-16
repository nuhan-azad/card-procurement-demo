"""Phase 7: dashboard definitions, the view writer and the read-only Workspace client."""

from __future__ import annotations

import pytest

from co_pa import dashboard as dash
from co_pa import forecast_io
from co_pa.config import Secret, Settings
from co_pa.forecast_views import ViewDef
from co_pa.model_defs import load_model
from co_pa.workspace_api import WorkspaceReader

MODEL = load_model()
PAGES = dash.build_pages(MODEL)
VIEWS = dash.all_views(PAGES)


def settings() -> Settings:
    return Settings(
        base_url="https://host.planninganalytics.saas.ibm.com/api/TENANT/v0/tm1/PA101/",
        database="PA101",
        user="apikey",
        api_key=Secret("super-secret-key"),
        timeout=5.0,
    )


def test_there_are_seven_numbered_pages_each_with_views():
    assert [p.number for p in PAGES] == [1, 2, 3, 4, 5, 6, 7]
    assert all(p.views and p.notes and p.question for p in PAGES)


def test_view_names_are_prefixed_unique_and_match_their_page():
    names = [v.name for v in VIEWS]
    assert len(names) == len(set(names))
    for page in PAGES:
        for v in page.views:
            assert v.name.startswith(f"{dash.VIEW_PREFIX}{page.number:02d}_")


def test_every_view_is_sound_against_the_model():
    for v in VIEWS:
        assert dash.check_view(MODEL, v) == [], v.name


def test_every_view_is_a_two_axis_select():
    for v in VIEWS:
        assert v.mdx.startswith("SELECT ") and " ON 0" in v.mdx and " ON 1" in v.mdx
        assert "ON 2" not in v.mdx


def test_kpis_are_sound_and_headline_is_saving_not_working_capital():
    for page in PAGES:
        for k in page.kpis:
            assert dash.check_kpi(MODEL, k) == [], k.name
    names = [k.name for k in PAGES[0].kpis]
    assert "Cost saving, Base" in names and "Cost saving, Downside" in names
    saving = [k for k in PAGES[0].kpis if k.name.startswith("Cost saving,")]
    assert all(k.coords["CO_Summary_Measure"] == "Savings vs Baseline" for k in saving)
    wc = [k for k in PAGES[0].kpis if k.name.startswith("Working capital")]
    assert wc and all("Working Capital" in k.coords["CO_Summary_Measure"] for k in wc)


def test_the_saving_view_and_working_capital_view_are_separate():
    by_name = {v.name: v for v in VIEWS}
    saving = by_name["CO_Dash_01_Headline_Saving"].mdx
    capital = by_name["CO_Dash_01_Working_Capital"].mdx
    assert "Working Capital" not in saving
    assert "Savings vs Baseline" not in capital
    for scenario in ("Base", "Upside", "Downside"):
        assert f"[{scenario}]" in saving


def test_page_notes_carry_the_required_wording():
    p1 = " ".join(PAGES[0].notes)
    assert "Base" in p1 and "Downside" in p1 and "87%" in p1 and "never inside" not in p1
    assert "separate tile" in p1
    assert "yardstick" in " ".join(PAGES[2].notes)
    assert "native" in " ".join(PAGES[1].notes)
    assert "87%" in " ".join(PAGES[6].notes)


def test_forecast_page_never_shows_uncertainty_bands():
    for v in PAGES[1].views:
        assert "Lower Bound" not in v.mdx and "Upper Bound" not in v.mdx


def test_check_view_flags_bad_views():
    bad_name = ViewDef(
        "CO_Card_Demand", "Other", "SELECT {} ON 0, {} ON 1 FROM [CO_Card_Demand]", "x"
    )
    assert any("must start with" in p for p in dash.check_view(MODEL, bad_name))
    ghost = ViewDef(
        "CO_Card_Demand",
        "CO_Dash_99_x",
        "SELECT {[CO_Time].[CO_Time].[1999-01]} ON 0, {} ON 1 FROM [CO_Card_Demand]",
        "x",
    )
    assert any("no member" in p for p in dash.check_view(MODEL, ghost))
    no_cube = ViewDef("CO_Nope", "CO_Dash_99_y", "SELECT", "x")
    assert any("unknown cube" in p for p in dash.check_view(MODEL, no_cube))


class FakeViews:
    def __init__(self):
        self.created, self.updated = [], []

    def exists(self, cube, name, private=None):
        return name in self.created

    def create(self, view, private=False):
        self.created.append(view.name)

    def update(self, view, private=False):
        self.updated.append(view.name)


class FakeService:
    def __init__(self):
        self.views = FakeViews()


def test_view_writer_accepts_only_its_own_prefix():
    v = ViewDef("CO_Card_Demand", "CO_Dash_01_x", "SELECT", "x")
    svc = FakeService()
    assert forecast_io.ensure_views(svc, [v], prefix="CO_Dash_") == [
        ("created", "CO_Card_Demand/CO_Dash_01_x")
    ]
    with pytest.raises(ValueError):
        forecast_io.ensure_views(svc, [v])  # default prefix is still CO_Fcst_
    with pytest.raises(ValueError):
        forecast_io.ensure_views(svc, [ViewDef("C", "Other", "S", "x")], prefix="CO_Dash_")
    for prefix in ("", "CO_", "Other_"):
        with pytest.raises(ValueError):
            forecast_io.ensure_views(svc, [v], prefix=prefix)


class FakeSession:
    def __init__(self):
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse(url)

    def __getattr__(self, name):  # any non-GET method must not be reachable
        raise AssertionError(f"unexpected HTTP method {name}")


class FakeResponse:
    def __init__(self, url):
        self.url = url

    def raise_for_status(self):
        return None

    def json(self):
        return {"value": [{"name": "A", "path": "/shared/A", "type": "folder"}]}


def test_workspace_reader_only_issues_gets_with_a_timeout_and_tls():
    session = FakeSession()
    reader = WorkspaceReader(settings(), session=session)
    assets = reader.list_assets("shared")
    assert [a.path for a in assets] == ["/shared/A"]
    assert len(session.calls) == 2
    login_url, login_kwargs = session.calls[0]
    assert (
        login_url
        == "https://host.planninganalytics.saas.ibm.com/api/TENANT/v0/rolemgmt/v1/users/me"
    )
    assert login_kwargs["auth"] == ("apikey", "super-secret-key")
    assert session.calls[1][0].endswith("/api/v1/content/assets(path='shared')/assets")
    for _, kwargs in session.calls:
        assert kwargs["timeout"] == 5.0
        assert "verify" not in kwargs  # TLS verification is never turned off


def test_workspace_reader_rejects_unsafe_paths():
    reader = WorkspaceReader(settings(), session=FakeSession())
    for bad in ("a'b", "a(b", "a\\b"):
        with pytest.raises(ValueError):
            reader.assets_url(bad)


def test_workspace_module_has_no_write_methods():
    import inspect

    from co_pa import workspace_api

    source = inspect.getsource(workspace_api)
    for verb in (".post(", ".put(", ".patch(", ".delete("):
        assert verb not in source
