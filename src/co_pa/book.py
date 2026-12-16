"""Phase 7: build the seven-tab Planning Analytics Workspace book from the CO_Dash_ view MDX.

Pure functions, no I/O. The JSON shapes were learned from two cube-view widgets and one text widget
that the user saved by hand in the book `CO Card Optimization`; `tests/unit/test_phase7_book.py`
rebuilds those two widgets from their MDX and checks the generated query state is identical.

Only table (cube viewer) widgets and text widgets are generated. No chart widget was ever saved
by hand, so none is generated; a table can be switched to a chart in Workspace.
"""

from __future__ import annotations

import base64
import copy
import html
import io
import json
import re
import uuid
import zipfile
from dataclasses import dataclass

ID = "ICCFMemento.internal.id"
_P = "com.ibm.ba.pm.harmony."
SERVER = "PA101"

_MDX = re.compile(
    r"^SELECT (?P<cols>.+) ON 0, (?P<rows>.+) ON 1 FROM \[(?P<cube>\w+)\]"
    r"(?: WHERE \((?P<where>.+)\))?\s*$",
    re.S,
)
_REF = re.compile(r"\[(\w+)\]\.\[\1\]\.\[([^\]]+)\]")


@dataclass(frozen=True)
class Axis:
    """One MDX axis: factors, each a list of (dimension, members) per tuple slot."""

    factors: list[list[tuple[str, list[str]]]]
    tuples: bool  # True when any factor pairs members of different dimensions
    text: str  # the axis expression with ", " collapsed to ","


@dataclass(frozen=True)
class ParsedView:
    cube: str
    columns: Axis
    rows: Axis
    slicers: list[tuple[str, str]]


def _parse_axis(text: str) -> Axis:
    factors: list[list[tuple[str, list[str]]]] = []
    tuples = False
    for part in text.split(" * "):
        part = part.strip()
        if part.startswith("{("):
            tuples = True
            groups = re.findall(r"\(([^()]+)\)", part)
            slots: list[tuple[str, list[str]]] = []
            for group in groups:
                refs = _REF.findall(group)
                for i, (dim, member) in enumerate(refs):
                    if len(slots) <= i:
                        slots.append((dim, []))
                    slots[i][1].append(member)
            factors.append(slots)
        else:
            refs = _REF.findall(part)
            dims = {d for d, _ in refs}
            if len(dims) != 1:
                raise ValueError(f"Axis factor mixes dimensions: {part[:80]}")
            factors.append([(refs[0][0], [m for _, m in refs])])
    return Axis(factors, tuples, text.replace(", ", ","))


def parse_mdx(mdx: str) -> ParsedView:
    m = _MDX.match(mdx.strip())
    if not m:
        raise ValueError("MDX is not in the SELECT .. ON 0, .. ON 1 FROM [cube] WHERE (..) form.")
    slicers = _REF.findall(m.group("where") or "")
    return ParsedView(
        m.group("cube"), _parse_axis(m.group("cols")), _parse_axis(m.group("rows")), slicers
    )


def _hierarchy(dim: str) -> dict:
    return {ID: _P + "common.tm1model.identifiers.HierarchyID", "guid": f"[{dim}].[{dim}]"}


def _ref(dim: str, member: str) -> str:
    return f"[{dim}].[{dim}].[{member}]"


def _literal(expression: str) -> dict:
    return {ID: _P + "query.api.specifiers.set.MemberSetLiteral", "expression": expression}


def _drills(dim: str) -> dict:
    return {
        ID: "java.util.ArrayList",
        "item": {
            ID: _P + "query.api.specifiers.drill.HierarchyDrill",
            "hierarchyID": _hierarchy(dim),
            "level": {ID: _P + "query.api.specifiers.drill.RelativeDrillLevel", "str": "FULL"},
        },
    }


def _expression(dim: str, base: dict | None, dynamic: bool) -> dict:
    expr = {
        ID: _P + "query.core.state.ExpressionState",
        "hierarchyID": _hierarchy(dim),
        "setCaption": "",
        "isDynamic": "true" if dynamic else "false",
        "isPrivate": "false",
        "isDefault": "false",
        "isExpandAbove": "false",
        "rollupLocation": "LEADING",
        "drills": _drills(dim),
    }
    if base is not None:
        expr["baseMemberSet"] = base
        expr["alias"] = {ID: _P + "common.tm1model.identifiers.AttributeID", "guid": ""}
    return expr


def _base_set(dim: str, members: list[str], paired: bool) -> dict:
    if paired:
        return {
            ID: _P + "query.api.specifiers.set.MemberSetUnion",
            "memberSets": {
                ID: "java.util.ArrayList",
                "item": [_literal("{" + _ref(dim, m) + "}") for m in members],
            },
        }
    return _literal("{" + ",".join(_ref(dim, m) for m in members) + "}")


def _edge(axis: Axis) -> dict:
    states = []
    for factor in axis.factors:
        paired = len(factor) > 1
        for dim, members in factor:
            states.append(
                {
                    ID: _P + "query.core.state.DimensionState",
                    "expression": _expression(dim, _base_set(dim, members, paired), False),
                }
            )
    edge = {
        ID: _P + "query.core.state.OrdinateEdgeState",
        "dimensions": {
            ID: _P + "query.core.state.DimensionStateMap",
            "list": {ID: "java.util.ArrayList", "item": states[0] if len(states) == 1 else states},
        },
        "zeroTreatment": "INCLUDE_ZEROS",
    }
    if axis.tuples:
        edge["tupleOverride"] = _literal(axis.text)
    return edge


def _page_edge(dim: str, member: str) -> dict:
    return {
        "key": {ID: _P + "query.api.specifiers.PageEdgeID", "hierarchy": _hierarchy(dim)},
        "value": {
            ID: _P + "query.core.state.PageEdgeState",
            "dimensionState": {
                ID: _P + "query.core.state.DimensionState",
                "expression": _expression(dim, None, True),
                "slices": {
                    ID: _P + "query.api.specifiers.selection.MemberSelection",
                    "member": {
                        ID: _P + "common.tm1model.identifiers.MemberID",
                        "guid": _ref(dim, member),
                    },
                    "hierarchyID": _hierarchy(dim),
                    "scope": "REGULAR",
                    "matchScope": "SET_AND_DESCENDANTS",
                },
            },
            "isHidden": "false",
        },
    }


_CELL_PROPERTIES = [
    "Ordinal",
    "Status",
    "Value",
    "FormatString",
    "FormattedValue",
    "Updateable",
    "RuleDerived",
    "Consolidated",
    "HasPicklist",
    "Renderer",
    "Annotated",
    "HasDrillthrough",
]


def query_state(view_name: str, mdx: str) -> dict:
    """The Workspace query memento for a saved public MDX view."""
    v = parse_mdx(mdx)
    return {
        "queryState": {
            ID: _P + "query.core.state.QueryState",
            "cubeID": {ID: _P + "common.tm1model.identifiers.CubeID", "guid": v.cube},
            "viewID": {
                ID: _P + "common.tm1model.identifiers.ViewID",
                "guid": f"[{v.cube}].[{view_name}]",
            },
            "viewVisibility": "PUBLIC",
            "viewCaption": view_name,
            "rowState": _edge(v.rows),
            "columnState": _edge(v.columns),
            "pageEdgeStates": [_page_edge(d, m) for d, m in v.slicers],
            "showCellValueAsOption": "CELLVALUE",
            "cellProperties": {
                ID: "java.util.ArrayList",
                "item": [
                    {ID: _P + "query.api.specifiers.cell.CellProperty", "value": p}
                    for p in _CELL_PROPERTIES
                ],
            },
            "isAutocalc": "true",
            "calculationInsertType": "ALL",
            "isAllowNoCubeExecution": "false",
        }
    }


def pack_query_state(state: dict) -> str:
    """Base64 zip holding query.json, the encoding Workspace stores in `queryState`."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("query.json", json.dumps(state, separators=(",", ":")))
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def unpack_query_state(blob: str) -> dict:
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(blob))) as z:
        return json.loads(z.read("query.json"))


def _style(x: float, y: float, w: float, h: float) -> dict:
    return {"top": f"{y}%", "left": f"{x}%", "width": f"{w}%", "height": f"{h}%"}


def _uuid() -> str:
    return str(uuid.uuid4())


# Widget scaffolding copied from the widgets saved by hand (all keys other than the generated ones
# are exactly what Workspace wrote).
_GRID_FLAGS = {
    "isColorCells": True,
    "drawBorderLines": True,
    "isAutomaticRowHeaderWidth": True,
    "isMemberSelectUseRowHeader": False,
    "dimensionOverview_sectionicons": False,
    "tableStyle": None,
    "isDeferredRecalcOnLeafUpdates": False,
    "isShowExpandCollapseRows": True,
    "dimensionOverview_viewswitcher": False,
    "syncInfo": {},
    "displayMode": "grid",
    "dimensionOverview_contextinformation": False,
    "dimensionOverview_sectionheaders": False,
    "isRowIndent": True,
    "isColumnIndent": True,
    "CommonAxisRange": True,
    "isShowExpandCollapseColumns": True,
    "isZoom80": None,
    "dimensionOverview_name": False,
    "UseColumnFocusedCharting": False,
    "boldConsolidation": True,
    "dimensionOverview_iconography": True,
}


def view_widget(view_name: str, mdx: str, x: float, y: float, w: float, h: float) -> dict:
    parsed = parse_mdx(mdx)
    outer, inner = f"content{_uuid()}", f"content{_uuid()}"
    row_dims = sum(len(f) for f in parsed.rows.factors)
    generic = {k: {"persist": True, "value": copy.deepcopy(v)} for k, v in _GRID_FLAGS.items()}
    generic["rowHeaderWidthValue"] = {
        "persist": True,
        "value": {str(i): 150 for i in range(row_dims)},
    }
    store = {"server": SERVER, "view": view_name, "cube": parsed.cube}
    return {
        "features": {
            "PAProperties": {
                "useCarbonCubeview": True,
                "AllowSetEditor": True,
                "isPrivateView": False,
                "tm1": dict(store),
                "sync": {"groupId": "sheet"},
            },
            "PALiveWidgetSync": {
                "isSandboxSynchronized": False,
                "isSynchronized": False,
                "synchedHierarchies": None,
            },
            "MetricsPropertyProvider": {"metricsType": "metric_impacts"},
            "Models_internal": {
                "data": {},
                "visTypeLocked": True,
                "name": {"translationTable": {}},
                "slotmapping": {"slots": [], "multiMeasureGroups": {}},
                "id": outer,
                "visId": "pacubeviewer",
                "type": "live",
            },
        },
        "relatedLayouts": "",
        "style": _style(x, y, w, h),
        "id": outer,
        "type": "widget",
        "items": [
            {
                "features": {
                    "Models_internal": {
                        "fillColor": "transparent",
                        "widgettype": "CubeViewer",
                        "data": {
                            "path": ["databases", SERVER, "Cubes", parsed.cube, "Views", view_name],
                            "useCarbonCubeview": True,
                            "mdvGridState": {
                                "uiState": {
                                    "scrollInfo": '{"row":0,"column":0}',
                                    "cellSizeInfo": (
                                        '{"row":{"sizes":{},"levelSizes":{},"levelDefaults":{}},'
                                        '"column":{"sizes":{},"levelSizes":{},"levelDefaults":{}}}'
                                    ),
                                },
                                "queryState": pack_query_state(query_state(view_name, mdx)),
                                "genericProperties": generic,
                            },
                            "parentStore": store,
                        },
                        "AllowSetEditor": True,
                        "name": "",
                        "id": inner,
                        "type": "tm1mdv",
                    }
                },
                "style": {"top": "0px", "left": "0px", "width": "100%", "height": "100%"},
                "id": inner,
                "type": "widget",
                "properties": {"titleMode": "noTitle", "showTitle": False, "selectable": False},
            }
        ],
    }


def _text_html(widget_id: str, body_html: str, font_px: int) -> str:
    return (
        '<div class="staticContent textFillNoScroll" dir="auto" style="border-radius: 0px; '
        'display: none;"><div class="summernote" style="display: none;"></div>'
        '<div class="note-editor"><div class="note-dropzone">  <div class="note-dropzone-message">'
        '</div></div><div class="note-editing-area"><div class="note-handle">'
        '<div class="note-control-selection"><div class="note-control-selection-bg"></div>'
        '<div class="note-control-holder note-control-nw"></div>'
        '<div class="note-control-holder note-control-ne"></div>'
        '<div class="note-control-holder note-control-sw"></div>'
        '<div class="note-control-sizing note-control-se"></div>'
        '<div class="note-control-selection-info"></div></div></div>'
        f'<div class="note-editable" contenteditable="false" id="{widget_id}Editable" '
        'style="padding: 10px;" spellcheck="false">'
        '<span class="textFitted responsiveColor responsiveFontSize responsiveFontFamily" '
        f'style="overflow-wrap: normal; font-size: {font_px}px;" '
        f'data-inner-margins="10px 10px 10px 10px">{body_html}</span></div></div></div></div>'
    )


def text_widget(body_html: str, x: float, y: float, w: float, h: float, font_px: int = 14) -> dict:
    widget_id = f"model{uuid.uuid4().hex[:16]}_00000000"
    return {
        "features": {
            "Models_internal": {
                "isResponsive": True,
                "borderRadius": 0,
                "visTypeLocked": True,
                "name": {"translationTable": {}},
                "id": widget_id,
                "placeholder": {"text": "Click to edit text", "showIcon": False},
                "type": "text",
                "content": {
                    "translationTable": {"Default": _text_html(widget_id, body_html, font_px)}
                },
            }
        },
        "relatedLayouts": "",
        "style": _style(x, y, w, h),
        "id": widget_id,
        "type": "widget",
    }


def heading_html(text: str) -> str:
    return f"<p><b>{html.escape(text)}</b></p>"


def bullets_html(title: str, items: list[str]) -> str:
    lis = "".join(f"<li>{html.escape(i)}</li>" for i in items)
    return f"<p><b>{html.escape(title)}</b></p><ul>{lis}</ul>"


def table_html(title: str, header: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{html.escape(c)}</th>" for c in header)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in r) + "</tr>" for r in rows
    )
    caption = f"<p><b>{html.escape(title)}</b></p>"
    return f'{caption}<table border="1" cellpadding="3"><tr>{head}</tr>{body}</table>'


@dataclass(frozen=True)
class Slot:
    """One widget on a tab: a view, or a text block, placed in percent of the page."""

    x: float
    y: float
    w: float
    h: float
    view: str | None = None
    text_html: str | None = None
    font_px: int = 14


def build_tab_items(slots: list[Slot], views: dict[str, str]) -> list[dict]:
    """Widgets for one tab; `views` maps a CO_Dash_ view name to its MDX."""
    out = []
    for s in slots:
        if (s.view is None) == (s.text_html is None):
            raise ValueError("A slot needs exactly one of view or text_html.")
        if s.view is not None:
            if s.view not in views:
                raise KeyError(f"No MDX for view {s.view}")
            out.append(view_widget(s.view, views[s.view], s.x, s.y, s.w, s.h))
        else:
            out.append(text_widget(s.text_html, s.x, s.y, s.w, s.h, s.font_px))
    return out


def apply_tabs(content: dict, tab_items: dict[str, list[dict]]) -> dict:
    """Copy of the book content with each named tab's page widgets replaced.

    The tab container, ids, titles, theme and all other book settings are kept. Only the widgets
    after the template indicator on the tab's page are replaced.
    """
    book = copy.deepcopy(content)
    titles = {t["title"]["translationTable"]["Default"]: t for t in book["layout"]["items"]}
    missing = set(tab_items) - set(titles)
    if missing:
        raise KeyError(f"Tabs not found in the book: {sorted(missing)}")
    for name, widgets in tab_items.items():
        page = titles[name]["items"][0]
        indicator = [i for i in page["items"] if i.get("type") == "templateIndicator"]
        page["items"] = indicator + widgets
    return book
