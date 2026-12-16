"""Safe-deployment scaffolding. Contains no remote write code.

Rules enforced here for every later phase:
- dry-run is the default; applying requires an explicit flag AND an approved target database
- only `CO_`-prefixed objects may be named in a deployment plan
- a manifest records every project-owned object
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .config import Settings
from .connection import CO_PREFIX
from .errors import DeploymentBlockedError

OBJECT_TYPES = ("dimension", "cube", "process", "view", "rule", "subset")
MANIFEST_VERSION = 1
DEFAULT_MANIFEST_PATH = Path(__file__).resolve().parents[2] / "results" / "manifest.json"


@dataclass(frozen=True)
class ManifestEntry:
    object_type: str
    name: str
    status: str = "planned"  # planned | deployed

    def __post_init__(self) -> None:
        if self.object_type not in OBJECT_TYPES:
            raise ValueError(f"Unknown object type: {self.object_type!r}")
        if not self.name.startswith(CO_PREFIX):
            raise ValueError(f"Project-owned objects must start with {CO_PREFIX!r}: {self.name!r}")


@dataclass
class Manifest:
    target_database: str
    entries: list[ManifestEntry] = field(default_factory=list)
    version: int = MANIFEST_VERSION
    created_utc: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def add(self, object_type: str, name: str, status: str = "planned") -> None:
        entry = ManifestEntry(object_type, name, status)
        if any(e.object_type == entry.object_type and e.name == entry.name for e in self.entries):
            return  # idempotent
        self.entries.append(entry)

    def owns(self, object_type: str, name: str) -> bool:
        return any(e.object_type == object_type and e.name == name for e in self.entries)

    def is_deployed(self, object_type: str, name: str) -> bool:
        """True only for objects this project actually created; a plan alone proves nothing."""
        return any(
            e.object_type == object_type and e.name == name and e.status == "deployed"
            for e in self.entries
        )

    def mark_deployed(self, object_type: str, name: str) -> None:
        self.add(object_type, name)
        self.entries = [
            ManifestEntry(e.object_type, e.name, "deployed")
            if e.object_type == object_type and e.name == name
            else e
            for e in self.entries
        ]

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> Manifest:
        data = json.loads(text)
        if data.get("version") != MANIFEST_VERSION:
            raise ValueError("Unsupported manifest version.")
        return cls(
            target_database=data["target_database"],
            entries=[ManifestEntry(**e) for e in data["entries"]],
            version=data["version"],
            created_utc=data["created_utc"],
        )

    def save(self, path: Path = DEFAULT_MANIFEST_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.to_json() + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path = DEFAULT_MANIFEST_PATH) -> Manifest:
        return cls.from_json(path.read_text(encoding="utf-8"))


def check_write_allowed(settings: Settings, dry_run: bool = True) -> None:
    """Gate for any future remote write. Raises unless the target is explicitly approved.

    Dry-run never raises. In this sub-task no caller passes dry_run=False.
    """
    if dry_run:
        return
    approved = settings.approved_target_database
    if not approved:
        raise DeploymentBlockedError(
            "No approved target database is configured. Remote writes are blocked until the "
            "user explicitly approves deployment."
        )
    if approved != settings.database:
        raise DeploymentBlockedError(
            "The connected database does not match the approved target database. "
            "Remote writes are blocked."
        )


def assert_project_owned(manifest: Manifest, object_type: str, name: str) -> None:
    """Refuse to touch anything that is not a manifest-listed, CO_-prefixed object."""
    if not name.startswith(CO_PREFIX) or not manifest.owns(object_type, name):
        raise DeploymentBlockedError(
            f"{object_type} {name!r} is not a project-owned object; it will not be modified."
        )
