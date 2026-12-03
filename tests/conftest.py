from pathlib import Path

import pytest
from config import DATA_DIR, FEWS_API_URL
from hydrobase_replay import load_snapshot, serve

from fewspy import Api


def pytest_addoption(parser):
    parser.addoption("--live-hydrobase", action="store_true", help="Run Hydrobase tests against the live service.")
    parser.addoption("--live-oauth", action="store_true", help="Enable credential-dependent OAuth integration tests.")
    parser.addoption("--live-fews", action="store_true", help="Test the FEWS service configured in the environment.")
    parser.addoption("--hydrobase-snapshot", type=Path, help="Local directory containing a Hydrobase recording.")


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    for item in items:
        if "api" in item.fixturenames:
            item.add_marker(pytest.mark.hydrobase)
        if item.get_closest_marker("integration") and not config.getoption("--live-oauth"):
            item.add_marker(pytest.mark.skip(reason="Live OAuth tests require --live-oauth."))


@pytest.fixture(scope="session")
def hydrobase_snapshot(pytestconfig):
    directory = pytestconfig.getoption("--hydrobase-snapshot")
    if directory is None:
        pytest.skip("Use --hydrobase-snapshot to replay a local Hydrobase recording.")
    return load_snapshot(directory)


@pytest.fixture(scope="session")
def api(request, pytestconfig):
    def connect(url):
        with pytest.MonkeyPatch.context() as environment:
            environment.delenv("FEWSPY_OAUTH2_TOKEN_URL", raising=False)
            return Api(url=url, ssl_verify=False)

    if pytestconfig.getoption("--live-hydrobase"):
        yield connect(FEWS_API_URL)
    else:
        with serve(request.getfixturevalue("hydrobase_snapshot")) as server:
            yield connect(server.url)
            server.assert_matched()


@pytest.fixture(scope="session")
def data_dir():
    return DATA_DIR
