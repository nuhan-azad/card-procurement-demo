import pytest

from co_pa.config import Secret, Settings
from co_pa.deploy_safety import (
    Manifest,
    ManifestEntry,
    assert_project_owned,
    check_write_allowed,
)
from co_pa.errors import DeploymentBlockedError


def _settings(approved=None, database="PA101"):
    return Settings(
        base_url="https://h.planninganalytics.saas.ibm.com/api/T/v0/tm1/PA101/",
        database=database,
        user="apikey",
        api_key=Secret("k"),
        approved_target_database=approved,
    )


def test_dry_run_always_allowed():
    check_write_allowed(_settings(), dry_run=True)


def test_write_blocked_without_approval():
    with pytest.raises(DeploymentBlockedError):
        check_write_allowed(_settings(), dry_run=False)


def test_write_blocked_on_target_mismatch():
    with pytest.raises(DeploymentBlockedError):
        check_write_allowed(_settings(approved="Other"), dry_run=False)


def test_write_allowed_only_when_approved_matches():
    check_write_allowed(_settings(approved="PA101"), dry_run=False)


def test_manifest_rejects_non_co_objects_and_unknown_types():
    with pytest.raises(ValueError, match="CO_"):
        ManifestEntry("cube", "Sales")
    with pytest.raises(ValueError, match="Unknown"):
        ManifestEntry("widget", "CO_X")


def test_manifest_idempotent_roundtrip(tmp_path):
    m = Manifest(target_database="PA101")
    m.add("cube", "CO_Card_Demand")
    m.add("cube", "CO_Card_Demand")
    assert len(m.entries) == 1
    path = tmp_path / "manifest.json"
    m.save(path)
    loaded = Manifest.load(path)
    assert loaded.entries == m.entries
    assert loaded.target_database == "PA101"


def test_only_manifest_listed_objects_are_project_owned():
    m = Manifest(target_database="PA101")
    m.add("cube", "CO_Card_Demand")
    assert_project_owned(m, "cube", "CO_Card_Demand")
    with pytest.raises(DeploymentBlockedError):
        assert_project_owned(m, "cube", "CO_Not_Listed")
    with pytest.raises(DeploymentBlockedError):
        assert_project_owned(m, "cube", "Sales")
