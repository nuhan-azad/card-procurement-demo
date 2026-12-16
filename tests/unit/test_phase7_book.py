"""Phase 7: Workspace book generation and the guarded book writer."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from co_pa import book, book_layout, book_writer
from co_pa.errors import DeploymentBlockedError

ROOT = Path(__file__).resolve().parents[2]
MDX = ROOT / "dashboards" / "mdx"
SAMPLE = ROOT / "dashboards" / "book" / "sample_widgets_book.json"


def _mdx(name: str) -> str:
    return (MDX / f"{name}.mdx").read_text(encoding="utf-8")


def _saved_widgets() -> list[dict]:
    content = json.loads(SAMPLE.read_text(encoding="utf-8"))
    return content["layout"]["items"][0]["items"][0]["items"]


@pytest.mark.parametrize("index", [1, 2])
def test_generated_query_state_equals_the_one_workspace_saved(index):
    widget = _saved_widgets()[index]
    data = widget["items"][0]["features"]["Models_internal"]["data"]
    name = data["path"][-1]
    saved = book.unpack_query_state(data["mdvGridState"]["queryState"])
    assert book.query_state(name, _mdx(name)) == saved


def test_pack_and_unpack_round_trip():
    state = book.query_state("CO_Dash_07_Saving_Matrix", _mdx("CO_Dash_07_Saving_Matrix"))
    assert book.unpack_query_state(book.pack_query_state(state)) == state


def test_every_view_mdx_parses_and_builds():
    names = sorted(p.stem for p in MDX.glob("CO_Dash_*.mdx"))
    assert len(names) == 24
    for name in names:
        widget = book.view_widget(name, _mdx(name), 0, 0, 10, 10)
        inner = widget["items"][0]["features"]["Models_internal"]["data"]
        assert inner["path"][-1] == name
        assert inner["parentStore"]["server"] == "PA101"


def test_unparseable_mdx_is_rejected():
    with pytest.raises(ValueError):
        book.parse_mdx("SELECT 1")


def test_slot_needs_exactly_one_of_view_or_text():
    with pytest.raises(ValueError):
        book.build_tab_items([book.Slot(0, 0, 1, 1)], {})
    with pytest.raises(KeyError):
        book.build_tab_items([book.Slot(0, 0, 1, 1, view="CO_Dash_missing")], {})


def _book_with_tabs() -> dict:
    tabs = [
        {
            "id": f"tab{i}",
            "title": {"translationTable": {"Default": t}},
            "items": [{"id": f"p{i}", "items": [{"type": "templateIndicator", "id": f"t{i}"}]}],
        }
        for i, t in enumerate(book_writer.EXPECTED_TABS)
    ]
    return {"layout": {"items": tabs}}


def test_apply_tabs_replaces_widgets_and_keeps_the_template_indicator():
    content = _book_with_tabs()
    out = book.apply_tabs(content, {"Inventory": [{"id": "w", "type": "widget"}]})
    page = out["layout"]["items"][4]["items"][0]["items"]
    assert [i["id"] for i in page] == ["t4", "w"]
    assert content["layout"]["items"][4]["items"][0]["items"][0]["id"] == "t4"  # input untouched
    assert book_writer.tab_titles(out) == book_writer.EXPECTED_TABS


def test_apply_tabs_rejects_an_unknown_tab():
    with pytest.raises(KeyError):
        book.apply_tabs(_book_with_tabs(), {"No such tab": []})


def test_assert_same_tabs_blocks_renamed_or_removed_tabs():
    old = _book_with_tabs()
    book_writer.assert_same_tabs(old, old)
    renamed = _book_with_tabs()
    renamed["layout"]["items"][0]["title"]["translationTable"]["Default"] = "Other"
    with pytest.raises(DeploymentBlockedError):
        book_writer.assert_same_tabs(old, renamed)
    dropped = _book_with_tabs()
    dropped["layout"]["items"].pop()
    with pytest.raises(DeploymentBlockedError):
        book_writer.assert_same_tabs(old, dropped)


def test_write_is_blocked_without_an_approved_target_database():
    class Settings:
        approved_target_database = None
        database = "PA101"

    with pytest.raises(DeploymentBlockedError):
        book_writer.write_book(object(), Settings(), _book_with_tabs(), Path("unused"))


def test_book_writer_is_locked_to_one_path_and_never_deletes():
    import inspect

    source = inspect.getsource(book_writer)
    assert book_writer.BOOK_PATH == "/shared/CO Card Optimization"
    assert source.count(".put(") == 1
    for verb in (".post(", ".patch(", ".delete("):
        assert verb not in source
    assert "verify=" not in source  # TLS verification stays on


def test_layout_has_geometry_for_every_view_and_stays_on_the_page():
    from co_pa.dashboard import build_pages
    from co_pa.model_defs import load_model

    pages = build_pages(load_model())
    for page in pages:
        for slot in book_layout.tab_slots(page):
            assert 0 <= slot.x and 0 <= slot.y
            assert slot.x + slot.w <= 100.01, (page.number, slot)
            assert slot.y + slot.h <= 100.01, (page.number, slot)


def test_every_generated_tab_places_each_page_view_once():
    from co_pa.dashboard import all_views, build_pages
    from co_pa.model_defs import load_model

    pages = build_pages(load_model())
    views = {v.name: v.mdx for v in all_views(pages)}
    new = book.apply_tabs(_book_with_tabs(), book_layout.build_tab_items(pages, views))
    placed = sorted(p[-1] for p in book_writer.view_paths(new))
    assert placed == sorted(views)


def test_page7_text_comes_from_the_phase6_files():
    html = book_layout.decomposition_html()
    assert "Base" in html and "Downside" in html
    assert "-8.0M" in html  # Downside total saving, from results/phase6/decomposition.csv
