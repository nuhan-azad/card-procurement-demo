import ssl
from unittest.mock import MagicMock, patch

import pytest
import requests
from TM1py.Exceptions import TM1pyNetworkException, TM1pyRestException, TM1pyTimeout

import connect  # scripts/connect.py via conftest path
from co_pa import errors
from co_pa.config import Secret, Settings
from co_pa.connection import open_service, probe_capabilities

KEY = "test-key-0123456789"


@pytest.fixture
def settings():
    return Settings(
        base_url="https://us-east-1.planninganalytics.saas.ibm.com/api/T/v0/tm1/PA101/",
        database="PA101",
        user="apikey",
        api_key=Secret(KEY),
    )


def _rest(status):
    return TM1pyRestException(f"body containing {KEY}", status, "reason", {})


CASES = [
    (_rest(401), errors.EXIT_AUTH, "401"),
    (_rest(403), errors.EXIT_PERMISSION, "403"),
    (_rest(404), errors.EXIT_NOT_FOUND, "404"),
    (TM1pyTimeout("GET", "https://x", 5), errors.EXIT_NETWORK, "network"),
    (requests.exceptions.ConnectTimeout("t"), errors.EXIT_NETWORK, "network"),
    (requests.exceptions.ConnectionError("c"), errors.EXIT_NETWORK, "network"),
    (TM1pyNetworkException("<html>", 502, "bad", {}), errors.EXIT_NETWORK, "network"),
    (requests.exceptions.SSLError("bad cert"), errors.EXIT_TLS, "TLS"),
    (ssl.SSLCertVerificationError("bad cert"), errors.EXIT_TLS, "TLS"),
    (_rest(500), errors.EXIT_UNEXPECTED, "unexpected"),
    (RuntimeError(f"boom {KEY}"), errors.EXIT_UNEXPECTED, "unexpected"),
]


@pytest.mark.parametrize(("exc", "code", "label"), CASES)
def test_open_service_classifies_failures(settings, exc, code, label):
    with patch("co_pa.connection.TM1Service", side_effect=exc):
        with pytest.raises(errors.CoPaError) as info, open_service(settings):
            pass
    assert info.value.exit_code == code
    assert label in info.value.label or label in info.value.message
    assert KEY not in info.value.message


@pytest.mark.parametrize(("exc", "code", "label"), CASES)
def test_cli_exit_code_and_no_secret_output(settings, exc, code, label, capsys):
    with (
        patch("connect.load_settings", return_value=settings),
        patch("co_pa.connection.TM1Service", side_effect=exc),
    ):
        assert connect.main([]) == code
    out = capsys.readouterr()
    assert KEY not in out.out + out.err


def test_config_error_exit_code(capsys):
    with patch("connect.load_settings", side_effect=errors.ConfigError("bad")):
        assert connect.main([]) == errors.EXIT_CONFIG
    assert "configuration error" in capsys.readouterr().err


def test_service_created_with_tls_verification_and_logged_out(settings):
    service = MagicMock()
    with patch("co_pa.connection.TM1Service", return_value=service) as ctor:
        with open_service(settings):
            pass
    kwargs = ctor.call_args.kwargs
    assert kwargs["verify"] is True
    assert kwargs["ssl"] is True
    assert kwargs["async_requests_mode"] is True
    assert kwargs["user"] == "apikey"
    service.logout.assert_called_once()


def test_successful_run_prints_report(settings, capsys):
    service = MagicMock()
    service.server.get_product_version.return_value = "12.5.0"
    service.cubes.get_all_names.return_value = ["Sales", "CO_Card_Demand"]
    service.dimensions.get_all_names.return_value = ["Region"]
    with (
        patch("connect.load_settings", return_value=settings),
        patch("co_pa.connection.TM1Service", return_value=service),
    ):
        assert connect.main([]) == 0
    out = capsys.readouterr().out
    assert "12.5.0" in out
    assert "1 cube(s)" in out
    service.cubes.get_all_names.assert_called_with(skip_control_cubes=True)


def test_include_control_flag(settings):
    service = MagicMock()
    service.server.get_product_version.return_value = "12"
    service.cubes.get_all_names.return_value = []
    service.dimensions.get_all_names.return_value = []
    with (
        patch("connect.load_settings", return_value=settings),
        patch("co_pa.connection.TM1Service", return_value=service),
    ):
        assert connect.main(["--include-control"]) == 0
    service.cubes.get_all_names.assert_called_with(skip_control_cubes=False)


def test_probe_records_denied_checks_and_never_writes():
    service = MagicMock()
    service.security.get_current_user.side_effect = _rest(403)
    service.cubes.get_all_names.return_value = ["A"]
    service.dimensions.get_all_names.return_value = ["B"]
    service.processes.get_all_names.return_value = ["CO_Load", "Other"]
    report = probe_capabilities(service)
    assert report.checks["read current user"].startswith("permission failure")
    assert report.checks["read cube names"] == "ok"
    assert report.existing_co_processes == ["CO_Load"]
    assert report.creation_assessment.startswith("unknown")
    for attr in ("create", "update", "delete", "update_or_create"):
        for svc in (service.cubes, service.dimensions, service.processes, service.security):
            assert not getattr(svc, attr).called


def test_probe_data_admin_is_likely():
    service = MagicMock()
    user = MagicMock()
    user.name = "me"
    user.groups = ["DataAdmin"]
    service.security.get_current_user.return_value = user
    service.processes.get_all_names.return_value = []
    report = probe_capabilities(service)
    assert report.is_data_admin is True
    assert report.creation_assessment.startswith("likely")


def test_redact():
    assert errors.redact(f"a {KEY} b", [KEY, ""]) == "a *** b"
