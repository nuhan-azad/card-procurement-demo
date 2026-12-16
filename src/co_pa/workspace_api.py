"""Read-only client for the Planning Analytics Workspace content API.

Verified on PA101 (Phase 7): a GET to `<host>/api/<tenant>/v0/rolemgmt/v1/users/me` with basic
auth `apikey:<key>` sets a `paSession` cookie, and that cookie works on
`GET <host>/api/v1/content/assets(path='shared')/assets`.

This module only issues GET requests; there is no way to write through it. The one write to
Workspace (the project's own book) lives in `book_writer.py`.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse

import requests

from .config import Settings
from .errors import ConfigError

DEFAULT_ROOT = "shared"


@dataclass(frozen=True)
class Asset:
    name: str
    path: str
    type: str
    kind: str | None = None


class WorkspaceReader:
    """GET-only session against the Workspace content API."""

    def __init__(self, settings: Settings, session: requests.Session | None = None):
        parsed = urlparse(settings.base_url)
        parts = [p for p in parsed.path.split("/") if p]
        if parsed.scheme != "https" or not parsed.hostname or len(parts) < 2:
            raise ConfigError("The base URL does not look like a Planning Analytics URL.")
        self._host = f"https://{parsed.hostname}"
        self._tenant = parts[1]
        self._timeout = settings.timeout
        self._settings = settings
        self._session = session or requests.Session()
        self._logged_in = False
        self._asset_ids: dict[str, str] = {}

    @property
    def host(self) -> str:
        return self._host

    @property
    def session(self) -> requests.Session:
        return self._session

    @property
    def timeout(self) -> float:
        return self._timeout

    @property
    def login_url(self) -> str:
        return f"{self._host}/api/{self._tenant}/v0/rolemgmt/v1/users/me"

    def assets_url(self, path: str = DEFAULT_ROOT) -> str:
        if "'" in path or any(c in path for c in "()\\"):
            raise ValueError("Unsupported characters in a Workspace path.")
        return f"{self._host}/api/v1/content/assets(path='{path}')/assets"

    def _get(self, url: str, **kwargs) -> requests.Response:
        # Certificate verification stays at the requests default (on); no override is passed.
        return self._session.get(url, timeout=self._timeout, **kwargs)

    def login(self) -> None:
        response = self._get(
            self.login_url, auth=(self._settings.user, self._settings.api_key.reveal())
        )
        response.raise_for_status()
        self._logged_in = True

    def ensure_login(self) -> None:
        if not self._logged_in:
            self.login()

    def get_content(self, asset_id: str) -> dict:
        """GET the book/dashboard layout JSON of an asset."""
        if not asset_id.replace("-", "").isalnum():
            raise ValueError("Unsupported characters in a Workspace asset id.")
        self.ensure_login()
        url = f"{self._host}/api/v1/content/assets('{asset_id}')/content"
        response = self._get(url, headers={"Accept": "application/json"})
        response.raise_for_status()
        return response.json()

    def find_asset_id(self, path: str) -> str:
        """Id of the asset at an absolute Workspace path, found by listing its parent folder."""
        parent, _, name = path.strip("/").rpartition("/")
        for a in self.list_assets(parent or DEFAULT_ROOT):
            if a.path == "/" + path.strip("/") and a.name == name:
                return self._asset_ids[a.path]
        raise ConfigError(f"No Workspace asset at /{path.strip('/')}.")

    def list_assets(self, path: str = DEFAULT_ROOT) -> list[Asset]:
        self.ensure_login()
        response = self._get(self.assets_url(path), headers={"Accept": "application/json"})
        response.raise_for_status()
        items = response.json().get("value", [])
        for a in items:
            self._asset_ids[a.get("path", "")] = a.get("id", "")
        return [
            Asset(a.get("name", ""), a.get("path", ""), a.get("type", ""), a.get("kind"))
            for a in items
        ]
