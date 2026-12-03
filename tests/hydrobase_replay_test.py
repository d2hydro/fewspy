import gzip
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.parse import parse_qsl, urlencode, urlsplit
from xml.etree.ElementTree import ParseError

import pandas as pd
import pytest
import requests
from geopandas import GeoDataFrame
from get_timeseries_test import kwargs as time_series_selection
from hydrobase_replay import BASE_PATH, REQUESTS, Response, request_key, serve
from lxml.etree import XMLSyntaxError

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


@pytest.mark.parametrize("status", [200, 503])
def test_empty_metadata_and_http_failures(monkeypatch, status):
    monkeypatch.delenv("FEWSPY_OAUTH2_TOKEN_URL", raising=False)
    responses = {
        key("filters"): json_response({"filters": []}),
        key("parameters"): json_response({"version": "1.31"}),
        key("locations-PI_JSON"): json_response({"locations": [], "geoDatum": "WGS 1984"}),
        key("qualifiers"): Response(200, (("Content-Type", "application/xml"),), b"<qualifiers/>"),
        key("timezone"): Response(200, (), b""),
    }
    if status == 503:
        responses = dict.fromkeys(responses, Response(503, (), b"Unavailable"))

    with serve(responses) as server:
        client = Api(server.url, validate_endpoint=False)
        assert client.get_filters() == []
        parameters = client.get_parameters()
        assert parameters.empty
        assert parameters.index.name == "id"
        qualifiers = client.get_qualifiers()
        assert qualifiers.empty
        assert qualifiers.index.name == "id"
        assert qualifiers.columns.tolist() == ["name", "group_id"]
        if status == 200:
            with pytest.raises(KeyError, match="location_id"):
                client.get_locations(document_format="PI_JSON")
            assert client.get_timezone_id() == ""
        else:
            assert client.get_locations(document_format="PI_JSON") is None
            with pytest.raises(UnboundLocalError):
                client.get_timezone_id()
        assert Counter(server.matched) == Counter(responses.keys())
        server.assert_matched()


def test_metadata_decode_errors_propagate(monkeypatch):
    monkeypatch.delenv("FEWSPY_OAUTH2_TOKEN_URL", raising=False)
    responses = {
        key("parameters"): json_response({"timeSeriesParameters": []}),
        key("filters"): Response(200, (("Content-Type", "application/json"),), b"invalid JSON"),
        key("qualifiers"): Response(200, (("Content-Type", "application/xml"),), b"<qualifiers>"),
    }
    with serve(responses) as server:
        client = Api(server.url, validate_endpoint=False)
        with pytest.raises(KeyError, match="uses_datum"):
            client.get_parameters()
        with pytest.raises(requests.exceptions.JSONDecodeError):
            client.get_filters()
        with pytest.raises(ParseError):
            client.get_qualifiers()
        assert Counter(server.matched) == Counter(responses.keys())
        server.assert_matched()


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
        default_frame = parallel.to_df()
        assert default_frame.columns.names == ["location_id", "parameter_id"]
        assert default_frame.columns.tolist() == [(location, parameter) for location in locations]
        pd.testing.assert_frame_equal(serial.to_df(), default_frame)
        assert len(parallel) == 2
        assert parallel.qualifier_ids == ["productie"]
        assert Counter(server.matched) == Counter(responses.keys())
        server.assert_matched()


@pytest.mark.parametrize("only_headers", [False, True])
def test_parallel_preserves_qualifiers_events_and_request_options(monkeypatch, only_headers):
    monkeypatch.delenv("FEWSPY_OAUTH2_TOKEN_URL", raising=False)
    qualifiers = ["observed", "estimated"]
    search_time = {"date": "2022-05-01", "time": "00:00:00"}
    series = []
    for qualifier, value in zip(qualifiers, [2.5, 3.5], strict=True):
        header = {
            "type": "instantaneous",
            "moduleInstanceId": "Measurements",
            "locationId": "station-1",
            "parameterId": "level",
            "qualifierId": [qualifier],
            "timeStep": {"unit": "nonequidistant"},
            "startDate": search_time,
            "endDate": search_time,
            "units": "m",
        }
        part = {"header": header}
        if only_headers:
            header.update(
                firstValueTime=search_time,
                lastValueTime=search_time,
                maxValue=str(value),
                minValue=str(value),
                valueCount="1",
            )
        else:
            part["events"] = [{**search_time, "value": str(value), "flag": "0"}]
        series.append(part)

    options = {
        "filter_id": "level",
        "location_ids": ["station-1", "station-2"],
        "parameter_ids": "level",
        "qualifier_ids": qualifiers,
        "start_time": datetime(2022, 5, 1),
        "end_time": datetime(2022, 5, 2),
        "thinning": 30,
        "omit_missing": False,
        "only_headers": only_headers,
        "show_statistics": only_headers,
    }
    query = {
        "filterId": "level",
        "locationIds": ["station-1", "station-2"],
        "parameterIds": "level",
        "qualifierIds": qualifiers,
        "startTime": "2022-05-01T00:00:00Z",
        "endTime": "2022-05-02T00:00:00Z",
        "thinning": "30",
        "omitMissing": "False",
        "documentFormat": "PI_JSON",
    }
    payload = {"version": "1.31", "timeZone": "1.0", "timeSeries": series}
    serial_query = {**query, "onlyHeaders": str(only_headers), "showStatistics": str(only_headers)}
    if only_headers:
        query.update(onlyHeaders="True", showStatistics="True")
    responses = {
        request_key("GET", BASE_PATH + "timeseries?" + urlencode(serial_query, doseq=True)): json_response(payload),
        request_key(
            "GET", BASE_PATH + "timeseries?" + urlencode({**query, "locationIds": "station-1"}, doseq=True)
        ): json_response(payload),
        request_key(
            "GET", BASE_PATH + "timeseries?" + urlencode({**query, "locationIds": "station-2"}, doseq=True)
        ): json_response({**payload, "timeSeries": []}),
    }
    with serve(responses) as server:
        client = Api(server.url, validate_endpoint=False)
        serial = client.get_time_series(**options)
        parallel = client.get_time_series(**options, parallel=True)
        assert Counter(server.matched) == Counter(responses.keys())
        server.assert_matched()

    assert (serial.version, serial.time_zone) == (parallel.version, parallel.time_zone) == ("1.31", 1.0)
    for result in (serial, parallel):
        assert len(result) == 2
        assert [ts.header.qualifier_id for ts in result.time_series] == [[qualifier] for qualifier in qualifiers]
        assert [ts.header.units for ts in result.time_series] == ["m", "m"]
        for ts, value in zip(result.time_series, [2.5, 3.5], strict=True):
            if only_headers:
                assert ts.events.empty
                assert ts.header.first_value_time == ts.header.last_value_time == datetime(2022, 5, 1)
                assert ts.header.min_value == ts.header.max_value == value
                assert ts.header.value_count == 1
            else:
                assert ts.events["value"].tolist() == [value]
                assert ts.events.index.tolist() == [datetime(2022, 4, 30, 23)]
        assert result.to_df(series_key="header").columns.is_unique
    for serial_ts, parallel_ts in zip(serial.time_series, parallel.time_series, strict=True):
        assert serial_ts.header.to_json() == parallel_ts.header.to_json()
        pd.testing.assert_frame_equal(serial_ts.events, parallel_ts.events)


@pytest.mark.parametrize("status", [200, 403])
@pytest.mark.parametrize("parallel", [False, True])
def test_empty_and_rejected_time_series_selection(monkeypatch, status, parallel):
    monkeypatch.delenv("FEWSPY_OAUTH2_TOKEN_URL", raising=False)
    query = {"documentFormat": "PI_JSON", "omitMissing": "True"}
    if not parallel:
        query.update(onlyHeaders="False", showStatistics="False")
    expected = request_key("GET", BASE_PATH + "timeseries?" + urlencode(query))
    payload = json_response({"version": "1.31", "timeZone": "1.0", "timeSeries": []})
    response = payload if status == 200 else Response(status, (), b"Forbidden")
    with serve({expected: response}) as server:
        client = Api(server.url, validate_endpoint=False)
        result = client.get_time_series(filter_id=None, parallel=parallel)
        assert isinstance(result, TimeSeriesSet)
        assert result.empty
        assert len(result) == 0
        assert result.version == ("1.31" if status == 200 else None)
        assert server.matched == [expected]
        server.assert_matched()


@pytest.mark.parametrize("ids", ["location_ids", "parameter_ids", "qualifier_ids"])
def test_parallel_empty_id_list_schedules_no_requests(monkeypatch, ids):
    monkeypatch.delenv("FEWSPY_OAUTH2_TOKEN_URL", raising=False)
    with serve({}) as server:
        client = Api(server.url, validate_endpoint=False)
        assert client.get_time_series("level", parallel=True, **{ids: []}).empty
        assert not server.matched
        server.assert_matched()


@pytest.mark.parametrize("parallel", [False, True])
def test_xml_time_series_over_http(monkeypatch, parallel):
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
        result = Api(server.url, ssl_verify=False).get_time_series(
            **time_series_selection, document_format="PI_XML", parallel=parallel
        )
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


@pytest.mark.parametrize("parallel", [False, True])
def test_malformed_xml_time_series_raises_over_http(monkeypatch, parallel):
    monkeypatch.delenv("FEWSPY_OAUTH2_TOKEN_URL", raising=False)
    expected = key("timeseries-PI_XML")
    response = Response(200, (("Content-Type", "application/xml"),), b"<TimeSeries>")
    with serve({expected: response}) as server:
        client = Api(server.url, validate_endpoint=False)
        with pytest.raises(XMLSyntaxError):
            client.get_time_series(**time_series_selection, document_format="PI_XML", parallel=parallel)
        assert server.matched == [expected]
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
