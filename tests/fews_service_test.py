from datetime import datetime, timezone

import config
import pandas as pd
import pytest
import requests
from config import parse_verify_setting, read_test_environment
from geopandas import GeoDataFrame

from fewspy import Api, BasicAuth, BearerTokenAuth, OAuth2ClientCredentialsAuth, TimeSeriesSet, oauth2_from_env

SELECTION_KEYS = (
    "FEWSPY_FEWS_LOCATION_ID",
    "FEWSPY_FEWS_PARAMETER_ID",
    "FEWSPY_FEWS_START_TIME",
    "FEWSPY_FEWS_END_TIME",
)


def service_auth(settings):
    if parse_verify_setting(settings.get("FEWSPY_USE_TEMP_TOKEN", "false")) is True:
        token = settings.get("FEWSPY_ACCESS_TOKEN")
        if not token:
            pytest.fail("Set FEWSPY_ACCESS_TOKEN to use bearer authentication.")
        return BearerTokenAuth(token)
    username = settings.get("FEWSPY_FEWS_USERNAME")
    password = settings.get("FEWSPY_FEWS_PASSWORD")
    if username or password:
        if not username or not password:
            pytest.fail("HTTP Basic requires FEWSPY_FEWS_USERNAME and FEWSPY_FEWS_PASSWORD.")
        return BasicAuth(username, password)
    return oauth2_from_env(settings)


@pytest.fixture(scope="module")
def service_settings(pytestconfig):
    if not pytestconfig.getoption("--live-fews"):
        pytest.skip("Testing a personal FEWS service requires --live-fews.")
    settings = read_test_environment()
    if not settings.get("FEWSPY_FEWS_URL"):
        pytest.fail("Set FEWSPY_FEWS_URL in .env to test your FEWS service.")
    return settings


@pytest.fixture(scope="module")
def fews_service(service_settings):
    auth = service_auth(service_settings)
    return Api(
        service_settings["FEWSPY_FEWS_URL"],
        auth=auth,
        ssl_verify=parse_verify_setting(service_settings.get("FEWSPY_FEWS_VERIFY", "true")),
        cert=service_settings.get("FEWSPY_FEWS_CERT"),
        validate_endpoint=auth is None,
    )


@pytest.mark.fews_service
def test_fews_metadata(fews_service, monkeypatch):
    timezone_id = fews_service.get_timezone_id()
    assert isinstance(timezone_id, str)
    assert timezone_id.strip()

    filters = fews_service.get_filters()
    assert isinstance(filters, list)
    assert filters and all(isinstance(item, dict) for item in filters)

    parameters = fews_service.get_parameters()
    assert isinstance(parameters, pd.DataFrame)
    assert parameters.index.name == "id"
    assert not parameters.empty

    locations = fews_service.get_locations()
    assert isinstance(locations, GeoDataFrame)
    assert locations.index.name == "location_id"
    assert not locations.empty

    get = requests.get

    def checked_get(*args, **kwargs):
        response = get(*args, **kwargs)
        assert response.status_code == 200, f"GET /qualifiers returned HTTP {response.status_code}"
        return response

    # The wrapper returns the same empty DataFrame for a valid empty response and an HTTP error.
    with monkeypatch.context() as qualifier_request:
        qualifier_request.setattr(requests, "get", checked_get)
        qualifiers = fews_service.get_qualifiers()
    assert isinstance(qualifiers, pd.DataFrame)
    assert qualifiers.index.name == "id"


def utc_date(value):
    date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return date.astimezone(timezone.utc) if date.tzinfo else date


@pytest.mark.fews_service
@pytest.mark.parametrize("parallel", [False, True], ids=["serial", "parallel"])
def test_fews_time_series(fews_service, service_settings, parallel):
    if missing := [key for key in SELECTION_KEYS if not service_settings.get(key)]:
        pytest.skip("Set " + ", ".join(missing) + " to test a known time series.")
    location, parameter, start, end = (service_settings[key] for key in SELECTION_KEYS)
    qualifier = service_settings.get("FEWSPY_FEWS_QUALIFIER_ID")
    result = fews_service.get_time_series(
        filter_id=service_settings.get("FEWSPY_FEWS_FILTER_ID") or None,
        location_ids=[location],
        parameter_ids=[parameter],
        qualifier_ids=[qualifier] if qualifier else None,
        start_time=utc_date(start),
        end_time=utc_date(end),
        parallel=parallel,
        series_key="header",
    )
    assert isinstance(result, TimeSeriesSet)
    assert not result.empty
    for series in result.time_series:
        assert series.header.location_id == location
        assert series.header.parameter_id == parameter
        if qualifier:
            assert qualifier in (series.header.qualifier_id or [])


def test_service_auth_supports_configured_credentials():
    settings = {
        "FEWSPY_OAUTH2_TOKEN_URL": "https://example.test/token",
        "FEWSPY_OAUTH2_CLIENT_ID": "client",
        "FEWSPY_OAUTH2_CLIENT_SECRET": "ignored",
        "FEWSPY_OAUTH2_SCOPE": "scope",
    }
    assert service_auth({}) is None
    assert isinstance(service_auth(settings), OAuth2ClientCredentialsAuth)
    settings.update(FEWSPY_FEWS_USERNAME="user", FEWSPY_FEWS_PASSWORD="pass")  # noqa: S106 - Dummy credentials.
    assert service_auth(settings).get_headers() == {"Authorization": "Basic dXNlcjpwYXNz"}
    settings.update(FEWSPY_USE_TEMP_TOKEN="true", FEWSPY_ACCESS_TOKEN="example")  # noqa: S106 - Dummy token.
    assert service_auth(settings).get_headers() == {"Authorization": "Bearer example"}


def test_read_test_environment_precedence(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "tests" / "data")
    (tmp_path / ".env").write_text("FEWSPY_FEWS_URL='https://example.test/env'\nFEWSPY_FEWS_CERT=cert.pem\n")
    (tmp_path / ".env.development").write_text("FEWSPY_FEWS_URL=https://example.test/dev\n")
    monkeypatch.delenv("FEWSPY_FEWS_URL", raising=False)
    monkeypatch.delenv("FEWSPY_FEWS_CERT", raising=False)
    assert read_test_environment()["FEWSPY_FEWS_URL"] == "https://example.test/dev"
    monkeypatch.setenv("FEWSPY_FEWS_URL", "https://example.test/process")
    settings = read_test_environment()
    assert settings["FEWSPY_FEWS_URL"] == "https://example.test/process"
    assert settings["FEWSPY_FEWS_CERT"] == "cert.pem"
