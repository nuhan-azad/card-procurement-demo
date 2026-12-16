"""Guarded write of the project's Planning Analytics Workspace book.

The only write this project makes to Workspace: one PUT of the layout JSON to the content endpoint
of the book `/shared/CO Card Optimization`, which the user created and authorised the project to
build in (Dec 2026). Everything else about Workspace stays read-only (`workspace_api.py`).

Guards, all enforced before the PUT:
- the approved-target-database gate (`check_write_allowed`) must pass;
- the asset must be at exactly BOOK_PATH and be of type `dashboard`;
- the new layout must keep the book's tab titles and ids, so nothing is added, removed or renamed;
- the current content is saved to a backup file first, and the PUT is read back and compared.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from .config import Settings
from .deploy_safety import check_write_allowed
from .errors import DeploymentBlockedError
from .workspace_api import WorkspaceReader

BOOK_PATH = "/shared/CO Card Optimization"
BOOK_TYPE = "dashboard"
EXPECTED_TABS = [
    "Executive Summary",
    "Demand Forecast",
    "Forecast Accuracy",
    "Supplier Allocation & Purchasing",
    "Inventory",
    "Cost & Savings",
    "Scenarios & Risk",
]


def tab_titles(content: dict) -> list[str]:
    return [t["title"]["translationTable"]["Default"] for t in content["layout"]["items"]]


def tab_ids(content: dict) -> list[str]:
    return [t["id"] for t in content["layout"]["items"]]


def assert_same_tabs(old: dict, new: dict) -> None:
    if tab_titles(new) != tab_titles(old) or tab_ids(new) != tab_ids(old):
        raise DeploymentBlockedError("The new layout changes the book's tabs; not writing.")


def _body(content: dict) -> dict:
    return {k: v for k, v in content.items() if not k.startswith("@odata")}


def view_paths(content: dict) -> list[list[str]]:
    """Every saved-view path embedded in a book, in tab order (used to verify a write)."""
    found: list[list[str]] = []

    def walk(node: object) -> None:
        if isinstance(node, dict):
            path = node.get("path")
            if isinstance(path, list) and path[:1] == ["databases"] and "Views" in path:
                found.append(path)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(content["layout"])
    return found


def write_book(
    reader: WorkspaceReader,
    settings: Settings,
    new_content: dict,
    backup_dir: Path,
) -> tuple[Path, str]:
    """Back up, PUT and verify. Returns (backup file, asset id)."""
    check_write_allowed(settings, dry_run=False)
    asset_id = reader.find_asset_id(BOOK_PATH)
    assets = {a.path: a for a in reader.list_assets("shared")}
    if assets[BOOK_PATH].type != BOOK_TYPE:
        raise DeploymentBlockedError(f"{BOOK_PATH} is not a book; not writing.")

    current = reader.get_content(asset_id)
    assert_same_tabs(current, new_content)

    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    backup = backup_dir / f"backup_{stamp}.json"
    backup.write_text(json.dumps(current, indent=1), encoding="utf-8")

    url = f"{reader.host}/api/v1/content/assets('{asset_id}')/content"
    # Certificate verification stays at the requests default (on); no override is passed.
    response = reader.session.put(
        url,
        json=_body(new_content),
        headers={"Accept": "application/json"},
        timeout=max(reader.timeout, 60),
    )
    response.raise_for_status()

    after = reader.get_content(asset_id)
    if _body(after)["layout"] != _body(new_content)["layout"]:
        raise DeploymentBlockedError(
            f"The book was written but reads back differently. Backup: {backup.name}."
        )
    return backup, asset_id
