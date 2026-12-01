"""Fixtures shared by the websocket end-to-end tests: a real API process and the Bearer header of its administrator."""

import pytest

from tests.e2e.test_api_process_endings import _login, _server
from tests.e2e.test_api_process_turn import _environment, _reachable


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    for name, port in (("postgres", 56532), ("redis", 56380)):
        if not _reachable(port):
            pytest.fail(f"The test stack's {name} is not reachable on 127.0.0.1:{port}; start the stack first")
    environment = _environment(tmp_path_factory.mktemp("workspaces"))
    with _server(environment, tmp_path_factory.mktemp("api") / "api.log") as (_, base):
        yield base


@pytest.fixture(scope="module")
def headers(api):
    return _login(api)
