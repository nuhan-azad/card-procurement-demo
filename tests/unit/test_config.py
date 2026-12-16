import pytest

from co_pa.config import Secret, load_settings
from co_pa.errors import ConfigError

KEY = "test-key-0123456789"


def _env(**overrides):
    base = {
        "PA_HOST": "us-east-1.planninganalytics.saas.ibm.com",
        "PA_TENANT_ID": "TENANT123",
        "PA_DATABASE": "PA101",
        "PA_API_KEY": KEY,
        "PA_USER": "apikey",
    }
    base.update(overrides)
    return {k: v for k, v in base.items() if v is not None}


def _load(tmp_path, **overrides):
    return load_settings(tmp_path / "none.env", tmp_path / "none.yaml", _env(**overrides))


def test_builds_expected_base_url(tmp_path):
    s = _load(tmp_path)
    assert s.base_url == (
        "https://us-east-1.planninganalytics.saas.ibm.com/api/TENANT123/v0/tm1/PA101/"
    )
    assert s.database == "PA101"
    assert s.user == "apikey"


def test_full_base_url_derives_database(tmp_path):
    url = "https://eu-central-1.planninganalytics.saas.ibm.com/api/T1/v0/tm1/OtherDb"
    s = _load(tmp_path, PA_BASE_URL=url, PA_HOST=None, PA_TENANT_ID=None, PA_DATABASE=None)
    assert s.database == "OtherDb"
    assert s.base_url.endswith("/OtherDb/")


def test_secret_never_appears_in_repr_or_format(tmp_path):
    s = _load(tmp_path)
    for text in (repr(s), str(s), f"{s.api_key}", repr(s.api_key), str(s.api_key)):
        assert KEY not in text
    assert s.api_key.reveal() == KEY
    assert Secret("") is not None and not Secret("")


@pytest.mark.parametrize(
    "overrides",
    [
        {"PA_API_KEY": None},
        {"PA_API_KEY": "<your-pa-api-key>"},
        {"PA_API_KEY": "Basic dGVzdC1rZXktMDEyMzQ1Njc4OQ=="},
        {"PA_API_KEY": "bearer abcdef0123456789"},
        {"PA_API_KEY": "abc def0123456789"},
        {"PA_HOST": "<region>.planninganalytics.saas.ibm.com"},
        {"PA_USER": "someone"},
        {"PA_HOST": "evil.example.org"},
        {"PA_HOST": "https://us-east-1.planninganalytics.saas.ibm.com"},
        {"PA_TENANT_ID": "bad/tenant"},
        {"PA_TIMEOUT": "abc"},
        {"PA_TIMEOUT": "0"},
    ],
)
def test_invalid_settings_rejected(tmp_path, overrides):
    with pytest.raises(ConfigError) as info:
        _load(tmp_path, **overrides)
    assert KEY not in info.value.message


def test_http_base_url_rejected(tmp_path):
    url = "http://us-east-1.planninganalytics.saas.ibm.com/api/T/v0/tm1/PA101/"
    with pytest.raises(ConfigError, match="HTTPS"):
        _load(tmp_path, PA_BASE_URL=url)


def test_precedence_env_over_dotenv_over_yaml(tmp_path):
    (tmp_path / "e.yaml").write_text(
        "host: us-east-1.planninganalytics.saas.ibm.com\ntenant_id: T\ndatabase: FromYaml\n"
    )
    (tmp_path / "e.env").write_text(f"PA_API_KEY={KEY}\nPA_USER=apikey\nPA_DATABASE=FromDotenv\n")
    s = load_settings(tmp_path / "e.env", tmp_path / "e.yaml", {})
    assert s.database == "FromDotenv"
    s = load_settings(tmp_path / "e.env", tmp_path / "e.yaml", {"PA_DATABASE": "FromEnv"})
    assert s.database == "FromEnv"
