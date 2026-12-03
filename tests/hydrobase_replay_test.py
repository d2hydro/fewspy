import gzip
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qsl, urlencode, urlsplit

import pytest
import requests
from get_timeseries_test import kwargs as time_series_selection
from hydrobase_replay import BASE_PATH, REQUESTS, Response, request_key, serve

from fewspy import Api


def key(name):
    return request_key("GET", BASE_PATH + REQUESTS[name])


def test_replay_preserves_status_body_and_representation_headers():
    body = gzip.compress(b'{"version":"1.31"}')
    headers = (("Content-Type", "application/json"), ("Content-Encoding", "gzip"))
    with serve({key("timeseries-PI_JSON"): Response(500, headers, body)}) as server:
        parts = urlsplit(REQUESTS["timeseries-PI_JSON"])
        pairs = sorted(parse_qsl(parts.query), key=lambda pair: pair[0], reverse=True)
        url = server.url + parts.path + "?" + urlencode(pairs)
        assert "+" in url
        with requests.get(url, stream=True, timeout=5) as response:
            assert response.status_code == 500
            assert response.headers["Content-Type"] == "application/json"
            assert response.headers["Content-Encoding"] == "gzip"
            assert response.raw.read() == body
        server.assert_matched()
    assert server.socket.fileno() == -1


@pytest.mark.parametrize(
    ("method", "changes"),
    [
        ("POST", {}),
        ("GET", {"filterId": ""}),
        ("GET", {"omitMissing": None}),
        ("GET", {"startTime": "2022-05-02T00:00:00Z"}),
        ("GET", {"documentFormat": "PI_XML"}),
        ("GET", {"parameterIds": ["different"]}),
        ("GET", {"extra": "parameter"}),
        ("GET", {"locations_reversed": True}),
        ("GET", {"location_repeated": True}),
    ],
)
def test_unrecorded_requests_are_visible(method, changes):
    target = urlsplit(REQUESTS["timeseries-PI_JSON"])
    pairs = parse_qsl(target.query)
    if "locations_reversed" in changes:
        locations = [(name, value) for name, value in pairs if name == "locationIds"]
        pairs = [(name, value) for name, value in pairs if name != "locationIds"] + locations[::-1]
    elif "location_repeated" in changes:
        pairs.append(next(pair for pair in pairs if pair[0] == "locationIds"))
    else:
        pairs = [(name, value) for name, value in pairs if name not in changes]
        pairs.extend((name, value) for name, value in changes.items() if value is not None)
    with serve({key("timeseries-PI_JSON"): Response(200, (), b"")}) as server:
        response = requests.request(method, server.url + target.path, params=pairs, timeout=5)
        assert response.status_code == (501 if method == "POST" else 400)
        with pytest.raises(AssertionError, match="Unrecorded Hydrobase requests"):
            server.assert_matched()


def test_serial_and_parallel_client_requests_over_http(monkeypatch):
    monkeypatch.delenv("FEWSPY_OAUTH2_TOKEN_URL", raising=False)
    version = {"version": "1.31", "timeZone": "1.0"}
    locations = time_series_selection["location_ids"]
    parameter = time_series_selection["parameter_ids"][1]
    time_series = [
        {
            "header": {
                "type": "instantaneous",
                "locationId": location,
                "parameterId": parameter,
                "qualifierId": ["productie"],
                "timeStep": {"unit": "nonequidistant"},
                "startDate": {"date": "2022-05-01", "time": "00:00:00"},
                "endDate": {"date": "2022-05-05", "time": "00:00:00"},
            },
            "events": [{"date": "2022-05-01", "time": "00:00:00", "value": str(i), "flag": "0"}],
        }
        for i, location in enumerate(locations, start=1)
    ]

    def reply(payload):
        return Response(200, (("Content-Type", "application/json"),), json.dumps(payload).encode())

    responses = {
        key("timezone-probe"): Response(200, (("Content-Type", "text/plain"),), b"GMT+01:00"),
        key("timeseries-PI_JSON"): reply({**version, "timeSeries": time_series}),
        key("timeseries-part-1-1"): reply({"version": "1.31"}),
        key("timeseries-part-2-1"): reply({"version": "1.31"}),
        key("timeseries-part-1-2"): reply({**version, "timeSeries": time_series[:1]}),
        key("timeseries-part-2-2"): reply({**version, "timeSeries": time_series[1:]}),
    }
    with serve(responses) as server:
        client = Api(server.url, ssl_verify=False)
        serial = client.get_time_series(**time_series_selection)
        parallel = client.get_time_series(**time_series_selection, qualifier_ids=["productie"], parallel=True)
        assert serial.to_df().equals(parallel.to_df())
        assert len(parallel) == 2
        assert parallel.qualifier_ids == ["productie"]
        assert Counter(server.matched) == Counter(responses.keys())
        server.assert_matched()


def test_every_original_response_round_trips(hydrobase_snapshot):
    def verify(case):
        name, target = case
        expected = hydrobase_snapshot[key(name)]
        with requests.get(server.url + target, stream=True, timeout=5) as response:
            assert response.status_code == expected.status
            for name, value in expected.headers:
                assert response.headers[name] == value
            assert response.raw.read() == expected.body

    with serve(hydrobase_snapshot) as server, ThreadPoolExecutor(max_workers=4) as threads:
        list(threads.map(verify, REQUESTS.items()))
        server.assert_matched()
