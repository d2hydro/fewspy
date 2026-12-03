import gzip
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qsl, urlencode, urlsplit

import pandas as pd
import pytest
import requests
from geopandas import GeoDataFrame
from get_timeseries_test import kwargs as time_series_selection
from hydrobase_replay import BASE_PATH, REQUESTS, Response, request_key, serve

from fewspy import Api, TimeSeriesSet


def key(name):
    return request_key("GET", BASE_PATH + REQUESTS[name])


def json_response(payload):
    return Response(200, (("Content-Type", "application/json"),), json.dumps(payload).encode())


@pytest.fixture(scope="module")
def metadata_replay():
    attributes = [{"name": "Owner", "type": "text", "id": "OWNER", "value": "Test water authority"}]
    location = {"locationId": "station-1", "shortName": "Test station", "attributes": attributes}
    timezone = Response(200, (("Content-Type", "text/plain"),), b"GMT+01:00")
    responses = {
        key("timezone-probe"): timezone,
        key("timezone"): timezone,
        key("filters"): json_response(
            {
                "version": "1.31",
                "filters": [{"id": "root", "name": "Root", "child": [{"id": "level", "name": "Level"}]}],
            }
        ),
        key("parameters"): json_response(
            {
                "version": "1.31",
                "timeSeriesParameters": [
                    {"id": "level", "name": "Water level", "displayUnit": "m", "usesDatum": "true"},
                    {"id": "discharge", "name": "Discharge", "displayUnit": "m3/s", "usesDatum": "false"},
                ],
            }
        ),
        key("locations-PI_JSON"): json_response(
            {
                "version": "1.31",
                "geoDatum": "Rijks Driehoekstelsel",
                "locations": [{**location, "x": "155000", "y": "463000"}],
            }
        ),
        key("locations-GEO_JSON"): json_response(
            {
                "type": "FeatureCollection",
                "crs": {"type": "EPSG", "properties": {"code": 28992}},
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [5.3872, 52.15517]},
                        "properties": location,
                    }
                ],
            }
        ),
        key("qualifiers"): Response(
            200,
            (("Content-Type", "application/xml"),),
            b"""<qualifiers xmlns="http://www.wldelft.nl/fews/PI" version="1.31">
  <qualifier id="observed"><name>Observed</name><groupId>Source</groupId></qualifier>
  <qualifier id="estimated"><name>Estimated</name></qualifier>
</qualifiers>""",
        ),
    }
    with serve(responses) as server:
        with pytest.MonkeyPatch.context() as environment:
            environment.delenv("FEWSPY_OAUTH2_TOKEN_URL", raising=False)
            client = Api(server.url, ssl_verify=False)
        yield client, server
        server.assert_matched()


def test_filters_over_http(metadata_replay):
    client, server = metadata_replay
    assert client.get_filters() == [{"id": "root", "name": "Root", "child": [{"id": "level", "name": "Level"}]}]
    assert key("filters") in server.matched


def test_parameters_over_http(metadata_replay):
    client, server = metadata_replay
    parameters = client.get_parameters()
    assert isinstance(parameters, pd.DataFrame)
    assert parameters.index.name == "id"
    assert parameters["uses_datum"].to_dict() == {"level": True, "discharge": False}
    assert parameters.loc["level", "display_unit"] == "m"
    assert key("parameters") in server.matched


@pytest.mark.parametrize("document_format", ["PI_JSON", "GEO_JSON"])
def test_locations_over_http(metadata_replay, document_format):
    client, server = metadata_replay
    locations = client.get_locations(attributes=["OWNER"], document_format=document_format)
    assert isinstance(locations, GeoDataFrame)
    assert locations.index.name == "location_id"
    assert locations.crs.to_epsg() == 28992
    assert locations.loc["station-1", "OWNER"] == "Test water authority"
    point = locations.geometry.loc["station-1"]
    assert (point.x, point.y) == pytest.approx((155000, 463000), abs=5)
    assert key(f"locations-{document_format}") in server.matched


def test_qualifiers_over_http(metadata_replay):
    client, server = metadata_replay
    qualifiers = client.get_qualifiers()
    assert isinstance(qualifiers, pd.DataFrame)
    assert qualifiers.index.name == "id"
    assert qualifiers["name"].to_dict() == {"observed": "Observed", "estimated": "Estimated"}
    assert qualifiers.loc["observed", "group_id"] == "Source"
    assert pd.isna(qualifiers.loc["estimated", "group_id"])
    assert key("qualifiers") in server.matched


def test_timezone_over_http(metadata_replay):
    client, server = metadata_replay
    assert key("timezone-probe") in server.matched
    assert client.get_timezone_id() == "GMT+01:00"
    assert key("timezone") in server.matched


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

    responses = {
        key("timezone-probe"): Response(200, (("Content-Type", "text/plain"),), b"GMT+01:00"),
        key("timeseries-PI_JSON"): json_response({**version, "timeSeries": time_series}),
        key("timeseries-part-1-1"): json_response({"version": "1.31"}),
        key("timeseries-part-2-1"): json_response({"version": "1.31"}),
        key("timeseries-part-1-2"): json_response({**version, "timeSeries": time_series[:1]}),
        key("timeseries-part-2-2"): json_response({**version, "timeSeries": time_series[1:]}),
    }
    with serve(responses) as server:
        client = Api(server.url, ssl_verify=False)
        serial = client.get_time_series(**time_series_selection)
        parallel = client.get_time_series(**time_series_selection, qualifier_ids=["productie"], parallel=True)
        assert isinstance(serial, TimeSeriesSet)
        assert isinstance(parallel, TimeSeriesSet)
        assert serial.to_df().equals(parallel.to_df())
        assert len(parallel) == 2
        assert parallel.qualifier_ids == ["productie"]
        assert Counter(server.matched) == Counter(responses.keys())
        server.assert_matched()


def test_xml_time_series_over_http(monkeypatch):
    monkeypatch.delenv("FEWSPY_OAUTH2_TOKEN_URL", raising=False)
    location = time_series_selection["location_ids"][0]
    parameter = time_series_selection["parameter_ids"][1]
    xml = f"""<TimeSeries xmlns="http://www.wldelft.nl/fews/PI" version="1.31">
  <timeZone>1.0</timeZone>
  <series>
    <header>
      <type>instantaneous</type>
      <locationId>{location}</locationId>
      <parameterId>{parameter}</parameterId>
      <qualifierId>observed</qualifierId>
      <timeStep unit="nonequidistant"/>
      <startDate date="2022-05-01" time="00:00:00"/>
      <endDate date="2022-05-05" time="00:00:00"/>
    </header>
    <event date="2022-05-01" time="00:00:00" value="2.5" flag="0"/>
  </series>
</TimeSeries>"""
    responses = {
        key("timezone-probe"): Response(200, (("Content-Type", "text/plain"),), b"GMT+01:00"),
        key("timeseries-PI_XML"): Response(200, (("Content-Type", "application/xml"),), xml.encode()),
    }
    with serve(responses) as server:
        result = Api(server.url, ssl_verify=False).get_time_series(**time_series_selection, document_format="PI_XML")
        assert isinstance(result, TimeSeriesSet)
        assert result.version == "1.31"
        assert result.time_zone == 1.0
        (series,) = result.time_series
        assert series.header.location_id == location
        assert series.header.parameter_id == parameter
        assert series.header.qualifier_id == ["observed"]
        assert series.events["value"].tolist() == [2.5]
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
