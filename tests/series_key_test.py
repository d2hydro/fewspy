import hashlib
import importlib
import json
import zipfile
from copy import deepcopy
from dataclasses import replace
from io import BytesIO
from math import isnan
from pathlib import Path

import pandas as pd
import pytest
from netCDF4 import Dataset

from fewspy import Api, SeriesKey
from fewspy.cache.manifest import FieldEndtry, Manifest
from fewspy.cache.time_series_cache import TimeSeriesCache
from fewspy.io.read_netcdf import read_netcdf, read_netcdf_from_content
from fewspy.io.read_parquet import read_parquet
from fewspy.io.read_xml import read_xml_from_string
from fewspy.io.write_netcdf import write_netcdf
from fewspy.time_series import Header, TimeSeries, TimeSeriesSet
from fewspy.wrappers.get_time_series_async import __result_async_to_time_series_set


@pytest.mark.parametrize("content", [b"", b"abc", b"FEWS" * 100_000], ids=["empty", "small", "multi-chunk"])
def test_manifest_file_digest(tmp_path, content):
    path = tmp_path / "series.nc"
    path.write_bytes(content)
    entry = FieldEndtry.from_file(path)
    assert entry.nbytes == len(content)
    assert entry.sha256 == hashlib.sha256(content).hexdigest()


def duplicate_series():

    source = json.loads((Path(__file__).parent / "data/pi_time_series.json").read_text())

    first = source["timeSeries"][0]

    second = deepcopy(first)

    second["header"]["moduleInstanceId"] = "another_module"

    source["timeSeries"] = [first, second]

    return TimeSeriesSet.from_dict(source)


def test_default_duplicate_columns():

    series = duplicate_series()

    df = series.to_df()

    assert df.columns.names == ["location_id", "parameter_id"]

    assert df.shape[1] == 2

    assert df.columns[0] == df.columns[1]

    pd.testing.assert_series_equal(df.iloc[:, 0], df.iloc[:, 1])


def test_default_netcdf_layout(tmp_path):

    series = duplicate_series()
    series.time_series[0].header.units = "m"
    series.time_series[1].header.units = "cm"

    series.to_netcdf(tmp_path)

    parameter = series.parameter_ids[0]

    assert [p.name for p in tmp_path.iterdir()] == [f"{parameter}.nc"]

    with Dataset(tmp_path / f"{parameter}.nc") as ds:
        assert len(ds.dimensions["stations"]) == 2

        assert ds.variables[parameter].dimensions == ("time", "stations")
        assert "units" not in ds.variables[parameter].ncattrs()

        assert "fewspy_headers" not in ds.ncattrs()

    restored = read_netcdf(tmp_path / f"{parameter}.nc")
    assert [ts.header.to_json() for ts in restored.time_series] == [ts.header.to_json() for ts in series.time_series]
    pd.testing.assert_frame_equal(restored.to_df(), series.to_df(), check_dtype=False)


def test_read_legacy_default_netcdf(tmp_path):
    folder = tmp_path / "filter"
    folder.mkdir()
    path = folder / "P.nc"
    with Dataset(path, "w", format="NETCDF4_CLASSIC") as ds:
        ds.parameter_id = "P"
        ds.createDimension("time", 1)
        ds.createDimension("stations", 2)
        ds.createDimension("char_leng_id", 1)
        time = ds.createVariable("time", "f8", ("time",))
        time.units = "seconds since 2024-01-01"
        time[:] = [0]
        ds.createVariable("station_id", "S1", ("stations", "char_leng_id"))[:] = [[b"A"], [b"B"]]
        ds.createVariable("P", "f4", ("time", "stations"))[:] = [[1.0, 2.0]]

    with pytest.warns(UserWarning, match="instantaneous"):
        restored = read_netcdf(path)
    assert [ts.header.location_id for ts in restored.time_series] == ["A", "B"]
    for ts in restored.time_series:
        assert ts.header.type == "instantaneous"
        assert ts.header.time_step == {}
        assert isnan(ts.header.miss_val)
        assert all(
            getattr(ts.header, field) is None for field in ("station_name", "x", "y", "lat", "lon", "z", "units")
        )

    manifest = Manifest(current_cache="20240101T000000", files=[FieldEndtry.from_file(path)])
    with TimeSeriesCache(manifest) as cache:
        cached = cache.get_time_series("filter", "P", location_ids=["B"])
    expected = restored.to_df().loc[:, [("B", "P")]]
    pd.testing.assert_frame_equal(cached, expected, check_dtype=False, check_index_type=False)


def test_read_existing_default_netcdf(data_dir):
    with pytest.warns(UserWarning, match="instantaneous"):
        restored = read_netcdf(data_dir / "io" / "tmx_to_netcdf" / "CL.berekend.nc")
    assert restored.parameter_ids == ["CL.berekend"]
    assert len(restored) > 0
    assert all(ts.header.units is None for ts in restored.time_series)


@pytest.fixture
def netcdf_series():
    index = pd.date_range("2025-01-01", periods=2, freq="h", name="datetime")
    header = Header(
        type="instantaneous",
        location_id="A",
        parameter_id="P",
        time_step={"unit": "hour", "multiplier": 1},
        start_date=index[0].to_pydatetime(),
        end_date=index[-1].to_pydatetime(),
    )
    return TimeSeries(header=header, events=pd.DataFrame({"value": [1.0, 2.0]}, index=index))


@pytest.mark.parametrize("units", ["seconds since 2000-01-01 00:00:00", "seconds", "months since 2000-01-01"])
def test_netcdf_time_units_keep_values_numeric(tmp_path, netcdf_series, units):
    netcdf_series.header.units = units
    directory = tmp_path / "filter"
    TimeSeriesSet(time_series=[netcdf_series]).to_netcdf(directory)

    path = directory / "P.nc"
    expected = netcdf_series.events["value"]
    with Dataset(path) as dataset:
        assert dataset["P"].units == units
        assert dataset["P"][:, 0].tolist() == expected.tolist()

    [restored] = read_netcdf(path).time_series
    assert restored.header.units == units
    assert pd.api.types.is_numeric_dtype(restored.events["value"])
    pd.testing.assert_series_equal(restored.events["value"], expected, check_dtype=False, check_freq=False)

    manifest = Manifest(current_cache="20250101T000000", files=[FieldEndtry.from_file(path)])
    with TimeSeriesCache(manifest) as cache:
        cached = cache.get_time_series("filter", "P", location_ids=["A"])[("A", "P")]
        common_time_axis = cache.common_time_axis
    assert pd.api.types.is_numeric_dtype(cached)
    assert cached.tolist() == expected.tolist()
    assert cached.index.tolist() == expected.index.tolist()
    assert common_time_axis.tolist() == expected.index.tolist()


def test_cache_time_units_preserve_scaling_and_missing_values(tmp_path, netcdf_series):
    netcdf_series.header.units = "months since 2000-01-01"
    directory = tmp_path / "filter"
    TimeSeriesSet(time_series=[netcdf_series]).to_netcdf(directory)

    path = directory / "P.nc"
    with Dataset(path, "a") as dataset:
        parameter = dataset["P"]
        parameter[1, 0] = -999.0
        parameter.missing_value = -999.0
        parameter.scale_factor = 2.0
        parameter.add_offset = 3.0

    manifest = Manifest(current_cache="20250101T000000", files=[FieldEndtry.from_file(path)])
    with TimeSeriesCache(manifest) as cache:
        cached = cache.get_time_series("filter", "P", location_ids=["A"])[("A", "P")]
    assert cached.iloc[0] == 5.0
    assert isnan(cached.iloc[1])


@pytest.mark.parametrize("parameter_id", ["char_leng_name", "char_leng_id"])
def test_netcdf_parameter_id_can_match_station_text_dimension(tmp_path, netcdf_series, parameter_id):
    netcdf_series.header.parameter_id = parameter_id
    netcdf_series.header.station_name = "Peilpunt A"
    TimeSeriesSet(time_series=[netcdf_series]).to_netcdf(tmp_path)

    path = tmp_path / f"{parameter_id}.nc"
    expected = netcdf_series.events["value"]
    with Dataset(path) as dataset:
        assert parameter_id not in dataset.dimensions
        assert dataset[parameter_id].dimensions == ("time", "stations")
        assert dataset[parameter_id][:, 0].tolist() == expected.tolist()
        assert dataset["station_names"][0].compressed().tobytes().decode("utf-8") == "Peilpunt A"

    [restored] = read_netcdf(path).time_series
    assert restored.header.parameter_id == parameter_id
    assert restored.header.station_name == "Peilpunt A"
    pd.testing.assert_series_equal(restored.events["value"], expected, check_dtype=False, check_freq=False)


@pytest.fixture
def header_series():

    base = {
        "type": "instantaneous",
        "location_id": "L",
        "parameter_id": "P",
        "time_step": {"unit": "hour", "multiplier": 1},
        "start_date": "2024-01-01T00:00:00",
        "end_date": "2024-01-01T01:00:00",
        "module_instance_id": "M",
        "value_type": "scalar",
        "time_series_type": "external historical",
    }

    variants = [
        {},
        {"module_instance_id": "M2"},
        {"value_type": "sample"},
        {"time_series_type": "simulated historical"},
        {"time_step": {"unit": "minute", "multiplier": 30}},
        {"qualifier_id": ["a"]},
        {"qualifier_id": ["a", "b"]},
        {"qualifier_id": ["a,b"]},
        {"qualifier_id": ["a", "a"]},
        {"time_step": {"unit": "second", "multiplier": 1, "divider": 2}},
        {"time_step": {"unit": "nonequidistant"}},
        {"location_id": "L2"},
    ]

    return TimeSeriesSet(
        time_series=[
            TimeSeries(
                header=Header(**(base | variant)),
                events=pd.DataFrame(
                    {"value": [float(i), float(i + 1)]},
                    index=pd.date_range("2024-01-01", periods=2, freq="h", name="datetime"),
                ),
            )
            for i, variant in enumerate(variants)
        ]
    )


def test_header_identity_and_dataframe(header_series):

    df = header_series.to_df(series_key="header")

    assert df.shape == (2, 12)

    assert df.columns.is_unique

    for i, series in enumerate(header_series.time_series):
        assert df[series.header.series_identity("header")].iloc[0] == i

    h = deepcopy(header_series.time_series[0].header)

    h.qualifier_id = []

    h.time_step = {"multiplier": 1, "unit": "hour"}

    assert h.series_identity("header") == header_series.time_series[0].header.series_identity("header")

    h.qualifier_id = ["a", "b"]

    assert h.series_identity("header") == header_series.time_series[6].header.series_identity("header")

    assert Header.from_json(h.to_json()).qualifier_id == ["a", "b"]


@pytest.mark.parametrize("series_key", ["header", SeriesKey.HEADER])
def test_netcdf_header_roundtrip(header_series, tmp_path, series_key):

    header_series.to_netcdf(tmp_path, series_key=series_key)

    files = list(tmp_path.glob("*.nc"))

    assert len(files) == 11  # same header at another location shares a file

    restored = TimeSeriesSet()

    for path in files:
        restored.time_series.extend(read_netcdf(path, series_key=series_key).time_series)

    expected = {ts.header.series_identity("header"): ts for ts in header_series.time_series}

    assert len(restored) == len(expected)

    for ts in restored.time_series:
        original = expected[ts.header.series_identity("header")]

        assert ts.header.to_json() == original.header.to_json()

        pd.testing.assert_frame_equal(ts.events, original.events, check_dtype=False, check_freq=False)

    again = tmp_path / "again"

    TimeSeriesSet(time_series=list(reversed(header_series.time_series))).to_netcdf(again, series_key=series_key)

    assert {p.name for p in files} == {p.name for p in again.glob("*.nc")}


@pytest.mark.parametrize("series_key", [None, "header"], ids=["default", "header"])
def test_netcdf_metadata_roundtrip_and_cache(header_series, tmp_path, series_key):
    first = header_series.time_series[0]
    first.header = replace(
        first.header,
        type="accumulative",
        qualifier_id=["meting"],
        station_name="Peilpunt IJmuiden \u2013 noord",
        x=0.0,
        y=491_000.0,
        lat=52.46,
        lon=4.57,
        z=-1.25,
        units="m",
        miss_val=-999.0,
    )
    second = TimeSeries(
        header=replace(first.header, location_id="L2", station_name=None, x=None, z=None),
        events=first.events * 2,
    )
    second.events.iloc[0, 0] = float("nan")
    series = TimeSeriesSet(time_series=[first, second])
    kwargs = {} if series_key is None else {"series_key": series_key}
    folder = tmp_path / "filter"

    series.to_netcdf(folder, **kwargs)
    [path] = folder.glob("*.nc")
    restored = read_netcdf(path, **kwargs)

    assert [ts.header.to_json() for ts in restored.time_series] == [ts.header.to_json() for ts in series.time_series]
    pd.testing.assert_frame_equal(restored.to_df(**kwargs), series.to_df(**kwargs), check_dtype=False, check_freq=False)

    manifest = Manifest(current_cache="20240101T000000", files=[FieldEndtry.from_file(path)])
    with TimeSeriesCache(manifest) as cache:
        cached = cache.get_time_series("filter", "P", start_time="2024-01-01T01:00", location_ids=["L2"], **kwargs)
    expected = TimeSeriesSet(time_series=[second]).to_df(**kwargs).iloc[1:]
    pd.testing.assert_frame_equal(cached, expected, check_dtype=False, check_freq=False, check_index_type=False)

    if series_key is None:
        with Dataset(path) as ds:
            assert ds["P"].units == "m"
            assert ds["station_names"][0].compressed().tobytes().decode("utf-8") == first.header.station_name
        overridden = read_netcdf(path, time_series_type="instantaneous", module_instance_id="override")
        assert [(ts.header.type, ts.header.module_instance_id) for ts in overridden.time_series] == [
            ("instantaneous", "override"),
            ("instantaneous", "override"),
        ]
        # A FEWS-style reader reconstructs the optional fields without embedded headers.
        with Dataset(path, mode="r+") as ds:
            ds["P"].delncattr("fewspy_headers")
        restored = read_netcdf(path, time_series_type="accumulative")
        for original, result in zip(series.time_series, restored.time_series, strict=True):
            for field in ("station_name", "x", "y", "lat", "lon", "z", "units"):
                assert getattr(result.header, field) == getattr(original.header, field)
    else:
        with pytest.raises(ValueError, match="series_key='header'"):
            read_netcdf(path)


@pytest.mark.parametrize("series_key", ["header", SeriesKey.HEADER])
def test_header_parquet_roundtrip(header_series, tmp_path, series_key):

    path = tmp_path / "series.parquet"

    header_series.to_parquet(path, series_key=series_key)

    restored = read_parquet(path, series_key=series_key)

    pd.testing.assert_frame_equal(header_series.to_df("header"), restored.to_df("header"), check_freq=False)


@pytest.mark.parametrize("removed", [("location_id",), ("parameter_id", "time_step")])
def test_parquet_missing_header_fields(header_series, tmp_path, removed):
    path = tmp_path / "series.parquet"
    header_series.to_parquet(path, series_key="header")
    df = pd.read_parquet(path)
    header = json.loads(df.attrs["fewspy_headers"][1])
    for field in removed:
        del header[field]
    df.attrs["fewspy_headers"][1] = json.dumps(header)
    df.to_parquet(path)

    with pytest.raises(ValueError) as error:
        read_parquet(path, series_key="header")
    assert str(error.value) == (
        "Parquet header for column '1' is missing required fields: " + ", ".join(sorted(removed))
    )


@pytest.mark.parametrize("headers", [None, []])
def test_parquet_missing_header_metadata(header_series, tmp_path, headers):
    path = tmp_path / "series.parquet"
    header_series.to_parquet(path, series_key="header")
    df = pd.read_parquet(path)
    df.attrs["fewspy_headers"] = headers
    df.to_parquet(path)

    message = (
        "Parquet is missing FEWS header metadata: fewspy_headers"
        if headers is None
        else f"Parquet has 0 FEWS headers for {len(df.columns)} columns"
    )
    with pytest.raises(ValueError, match=message):
        read_parquet(path, series_key="header")


def test_parquet_optional_header_fields(header_series, tmp_path):
    path = tmp_path / "series.parquet"
    header_series.to_parquet(path, series_key="header")
    df = pd.read_parquet(path)
    header = json.loads(df.attrs["fewspy_headers"][0])
    del header["module_instance_id"]
    del header["qualifier_id"]
    df.attrs["fewspy_headers"][0] = json.dumps(header)
    df.to_parquet(path)

    restored = read_parquet(path, series_key="header")
    assert restored.time_series[0].header.module_instance_id is None
    assert restored.time_series[0].header.qualifier_id is None


def test_collisions_fail_before_writing(header_series, tmp_path):

    with pytest.raises(ValueError, match="collision"):
        header_series.to_netcdf(tmp_path, series_key="header", file_template="same.nc")

    assert not list(tmp_path.iterdir())

    header_series.time_series.append(deepcopy(header_series.time_series[0]))

    with pytest.raises(ValueError, match="Duplicate"):
        header_series.to_netcdf(tmp_path, series_key="header")

    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("events", ["empty", "single", "unreliable"])
def test_sparse_netcdf(header_series, tmp_path, events):

    ts = header_series.time_series[0]

    if events == "empty":
        ts.events = ts.events.iloc[:0]

    elif events == "single":
        ts.events = ts.events.iloc[:1]

    else:
        ts.events["flag"] = 9

    TimeSeriesSet(time_series=[ts]).to_netcdf(tmp_path, series_key="header")

    restored = read_netcdf(next(tmp_path.glob("*.nc")), series_key="header")

    assert restored.time_series[0].header.series_identity("header") == ts.header.series_identity("header")


def test_zip_reads_all_header_files(header_series, tmp_path):

    header_series.to_netcdf(tmp_path, series_key="header")

    content = BytesIO()

    with zipfile.ZipFile(content, "w") as archive:
        for path in tmp_path.glob("*.nc"):
            archive.write(path, path.name)

    restored = read_netcdf_from_content(content.getvalue(), series_key="header")

    assert len(restored) == len(header_series)


@pytest.mark.parametrize("series_key", ["header", SeriesKey.HEADER])
def test_async_response_keeps_all_headers(series_key):

    source = json.loads((Path(__file__).parent / "data/pi_time_series.json").read_text())

    assert len(__result_async_to_time_series_set([source])) == 1

    result = __result_async_to_time_series_set([None, source], series_key=series_key)

    assert len(result) == len(source["timeSeries"])


def test_invalid_mode(header_series, tmp_path):

    with pytest.raises(ValueError, match="SeriesKey"):
        header_series.to_df("invalid")

    with pytest.raises(ValueError, match="SeriesKey"):
        header_series.to_netcdf(tmp_path, series_key="invalid")


def test_pi_header_fields_and_qualifiers():

    header = {
        "type": "instantaneous",
        "locationId": "L",
        "parameterId": "P",
        "moduleInstanceId": "M",
        "valueType": "scalar",
        "timeSeriesType": "external historical",
        "timeStep": {"unit": "second", "multiplier": "1", "divider": "2"},
        "qualifierId": ["a", "b"],
        "startDate": {"date": "2024-01-01", "time": "00:00:00"},
        "endDate": {"date": "2024-01-01", "time": "01:00:00"},
    }

    parsed = Header.from_dict(header)

    assert parsed.value_type == "scalar"

    assert parsed.time_series_type == "external historical"

    assert parsed.time_step["divider"] == 2

    assert parsed.qualifier_id == ["a", "b"]


@pytest.mark.parametrize("series_key", ["header", SeriesKey.HEADER])
def test_cache_preserves_full_header_selection(header_series, tmp_path, series_key):

    folder = tmp_path / "filter"
    header_series.to_netcdf(folder, series_key=series_key)
    manifest = Manifest(
        current_cache="20240101T000000",
        files=[FieldEndtry.from_file(p) for p in folder.glob("*.nc")],
    )
    cache = TimeSeriesCache(manifest)
    try:
        df = cache.get_time_series(
            "filter",
            "P",
            location_ids=["L"],
            start_time="2024-01-01T01:00:00",
            series_key=series_key,
        )
        assert df.shape == (1, 11)
        assert df.columns.is_unique
        assert set(df.columns.get_level_values("location_id")) == {"L"}
    finally:
        cache.close()


@pytest.mark.parametrize("series_key", ["location_parameter", SeriesKey.LOCATION_PARAMETER])
def test_default_explicit_mode(header_series, series_key):
    pd.testing.assert_frame_equal(header_series.to_df(), header_series.to_df(series_key))


@pytest.mark.parametrize("series_key", ["header", SeriesKey.HEADER])
def test_api_passes_header_mode(monkeypatch, series_key):

    module = importlib.import_module("fewspy.api")
    captured = []
    monkeypatch.setattr(module, "validate_url", lambda url, cert=None, ssl_verify=None: (url, False))
    monkeypatch.setattr(module, "get_time_series_async", lambda **kwargs: captured.append(kwargs))
    api = Api("https://example.com/", ssl_verify=False)
    api.get_time_series("filter", parallel=True, series_key=series_key)
    assert captured[0]["series_key"] is SeriesKey.HEADER
    assert "validate_series_key" not in captured[0]


def test_existing_file_collision(header_series, tmp_path):
    series = TimeSeriesSet(time_series=[header_series.time_series[0]])
    series.to_netcdf(tmp_path, file_template="fixed.nc", series_key="header")
    before = (tmp_path / "fixed.nc").read_bytes()
    series.time_series[0].header.module_instance_id = "changed"
    with pytest.raises(ValueError, match="overwrite"):
        series.to_netcdf(tmp_path, file_template="fixed.nc", series_key="header")
    assert (tmp_path / "fixed.nc").read_bytes() == before


def test_filename_escaping_and_unicode(header_series, tmp_path):
    series = TimeSeriesSet(time_series=[header_series.time_series[0]])
    series.time_series[0].header.parameter_id = "a/b:%"
    series.time_series[0].header.qualifier_id = ["x_y", "x/y"]
    series.time_series[0].header.location_id = "MÃƒÂ¼nchen"
    series.to_netcdf(tmp_path, series_key="header")
    path = next(tmp_path.glob("*.nc"))
    assert "%2F" in path.name
    restored = read_netcdf(path, series_key="header")
    assert restored.time_series[0].header.series_identity("header") == series.time_series[0].header.series_identity(
        "header"
    )


def test_selected_dataframe_writer(header_series, tmp_path):

    selected = header_series.to_df("header").iloc[:, [6, 1]]
    write_netcdf(selected, tmp_path, series_key="header")
    restored = TimeSeriesSet()
    for path in tmp_path.glob("*.nc"):
        restored.time_series.extend(read_netcdf(path, series_key="header").time_series)
    assert {ts.header.series_identity("header") for ts in restored.time_series} == set(selected.columns)


def test_missing_optional_identity_roundtrip(tmp_path):
    series = duplicate_series()
    series.to_netcdf(tmp_path, series_key="header")
    restored = [read_netcdf(p, series_key="header").time_series[0] for p in tmp_path.glob("*.nc")]
    assert {ts.header.series_identity("header") for ts in restored} == {
        ts.header.series_identity("header") for ts in series.time_series
    }


def test_empty_header_set(tmp_path):
    series = TimeSeriesSet()
    assert series.to_df("header").columns.nlevels == 7
    path = tmp_path / "empty.parquet"
    series.to_parquet(path, series_key="header")
    assert len(read_parquet(path, series_key="header")) == 0


def test_default_parquet_layout(tmp_path):
    source = json.loads((Path(__file__).parent / "data/pi_time_series.json").read_text())
    series = TimeSeriesSet.from_dict(source)
    path = tmp_path / "default.parquet"
    series.to_parquet(path, include_header=True)
    pd.testing.assert_frame_equal(pd.read_parquet(path), series.to_df())
    pd.testing.assert_frame_equal(read_parquet(path).to_df(), series.to_df())


def test_reject_missing_netcdf_header_metadata(tmp_path):
    duplicate_series().to_netcdf(tmp_path)
    with pytest.raises(ValueError, match="metadata"):
        read_netcdf(next(tmp_path.glob("*.nc")), series_key="header")


def test_xml_preserves_identity_fields():

    xml = """<TimeSeries xmlns="http://www.wldelft.nl/fews/PI" version="1.31">
    <timeZone>0</timeZone><series><header>
    <type>instantaneous</type><moduleInstanceId>M</moduleInstanceId>
    <valueType>scalar</valueType><locationId>L</locationId><parameterId>P</parameterId>
    <timeSeriesType>external historical</timeSeriesType>
    <timeStep unit="hour" multiplier="1"/><qualifierId>a</qualifierId><qualifierId>b</qualifierId>
    <startDate date="2024-01-01" time="00:00:00"/>
    <endDate date="2024-01-01" time="01:00:00"/>
    </header></series></TimeSeries>"""
    header = read_xml_from_string(xml).time_series[0].header
    assert header.qualifier_id == ["a", "b"]
    assert header.time_series_type == "external historical"
    assert header.value_type == "scalar"


@pytest.mark.parametrize(
    "qualifiers,expected",
    [
        (None, "P_[]_hour-1_scalar_M.nc"),
        ([], "P_[]_hour-1_scalar_M.nc"),
        (["q"], "P_[q]_hour-1_scalar_M.nc"),
        (["q1", "q2"], "P_[q1_q2]_hour-1_scalar_M.nc"),
    ],
)
def test_archive_names_and_metadata(header_series, tmp_path, qualifiers, expected):
    ts = header_series.time_series[0]
    ts.header.qualifier_id = qualifiers
    series = TimeSeriesSet(time_series=[ts])
    series.to_netcdf(tmp_path, series_key="header", file_naming="archive")
    assert [p.name for p in tmp_path.iterdir()] == [expected]
    restored = read_netcdf(tmp_path / expected, series_key="header")
    assert restored.time_series[0].header.to_json() == ts.header.to_json()
    pd.testing.assert_frame_equal(
        restored.to_df("header"),
        series.to_df("header"),
        check_dtype=False,
        check_freq=False,
    )


@pytest.mark.parametrize(
    "step,token",
    [
        ({"id": "SETS60", "unit": "second", "multiplier": 60}, "SETS60"),
        ({"unit": "minute", "multiplier": 15}, "minute-15"),
        ({"unit": "month"}, "month-1"),
        ({"unit": "second", "multiplier": 1, "divider": 2}, "second-1-div2"),
        ({"unit": "nonequidistant"}, "nonequidistant"),
    ],
)
def test_archive_timestep(header_series, tmp_path, step, token):
    ts = header_series.time_series[0]
    ts.header.time_step = step
    TimeSeriesSet(time_series=[ts]).to_netcdf(tmp_path, series_key="header", file_naming="archive")
    assert (tmp_path / f"P_[]_{token}_scalar_M.nc").is_file()


def test_archive_type_suffix_and_collision(header_series, tmp_path):
    series = TimeSeriesSet(time_series=[header_series.time_series[0], header_series.time_series[3]])
    with pytest.raises(ValueError, match="collision"):
        series.to_netcdf(tmp_path, series_key="header", file_naming="archive")
    assert not list(tmp_path.iterdir())
    series.to_netcdf(
        tmp_path,
        series_key="header",
        file_naming="archive",
        include_time_series_type=True,
    )
    assert {p.name for p in tmp_path.iterdir()} == {
        "P_[]_hour-1_scalar_M_external historical.nc",
        "P_[]_hour-1_scalar_M_simulated historical.nc",
    }


def test_archive_qualifier_collision(header_series, tmp_path):
    first = deepcopy(header_series.time_series[0])
    second = deepcopy(first)
    first.header.qualifier_id = ["a_b", "c"]
    second.header.qualifier_id = ["a", "b_c"]
    series = TimeSeriesSet(time_series=[first, second])
    with pytest.raises(ValueError, match="collision"):
        series.to_netcdf(tmp_path, series_key="header", file_naming="archive")
    assert not list(tmp_path.iterdir())
    TimeSeriesSet(time_series=[first]).to_netcdf(tmp_path, series_key="header", file_naming="archive")
    path = next(tmp_path.glob("*.nc"))
    before = path.read_bytes()
    with pytest.raises(ValueError, match="overwrite"):
        TimeSeriesSet(time_series=[second]).to_netcdf(tmp_path, series_key="header", file_naming="archive")
    assert path.read_bytes() == before


@pytest.mark.parametrize("bad", ["a/b", "a\\b", "a:b", "a?b", "a\x00b", "a\nb"])
def test_archive_invalid_characters(header_series, tmp_path, bad):
    ts = header_series.time_series[0]
    ts.header.qualifier_id = [bad]
    with pytest.raises(ValueError, match="Invalid"):
        TimeSeriesSet(time_series=[ts]).to_netcdf(tmp_path, series_key="header", file_naming="archive")
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("field", ["module_instance_id", "value_type", "time_series_type"])
def test_archive_missing_optional_fields(header_series, tmp_path, field):
    ts = header_series.time_series[0]
    setattr(ts.header, field, None)
    series = TimeSeriesSet(time_series=[ts])
    series.to_netcdf(
        tmp_path,
        series_key="header",
        file_naming="archive",
        include_time_series_type=True,
    )
    path = next(tmp_path.glob("*.nc"))
    expected = {
        "module_instance_id": "P_[]_hour-1_scalar_null_external historical.nc",
        "value_type": "P_[]_hour-1_M_external historical.nc",
        "time_series_type": "P_[]_hour-1_scalar_M.nc",
    }
    assert path.name == expected[field]
    restored = read_netcdf(path, series_key="header")
    assert restored.time_series[0].header.to_json() == ts.header.to_json()


@pytest.mark.parametrize("field", ["module_instance_id"])
def test_archive_null_token_collision(header_series, tmp_path, field):
    first = deepcopy(header_series.time_series[0])
    second = deepcopy(first)
    setattr(first.header, field, None)
    setattr(second.header, field, "null")
    with pytest.raises(ValueError, match="collision"):
        TimeSeriesSet(time_series=[first, second]).to_netcdf(
            tmp_path,
            series_key="header",
            file_naming="archive",
            include_time_series_type=True,
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("field", ["module_instance_id", "value_type", "time_series_type"])
def test_archive_empty_optional_fields_rejected(header_series, tmp_path, field):
    ts = header_series.time_series[0]
    setattr(ts.header, field, "")
    with pytest.raises(ValueError, match="requires nonempty"):
        TimeSeriesSet(time_series=[ts]).to_netcdf(
            tmp_path,
            series_key="header",
            file_naming="archive",
            include_time_series_type=True,
        )


@pytest.mark.parametrize(
    "options",
    [
        {"file_naming": "unknown"},
        {"file_naming": "archive"},
        {"include_time_series_type": True},
    ],
)
def test_archive_option_validation(tmp_path, options):
    with pytest.raises(ValueError):
        TimeSeriesSet().to_netcdf(tmp_path, **options)


def test_archive_modules_and_template(header_series, tmp_path):

    series = TimeSeriesSet(time_series=header_series.time_series[:2])
    write_netcdf(
        series.to_df("header"),
        tmp_path,
        series_key="header",
        file_naming="archive",
        file_template="prefix_{identity}.nc",
    )
    assert {p.name for p in tmp_path.iterdir()} == {
        "prefix_P_[]_hour-1_scalar_M.nc",
        "prefix_P_[]_hour-1_scalar_M2.nc",
    }


def test_archive_empty_qualifier_rejected(header_series, tmp_path):
    ts = header_series.time_series[0]
    ts.header.qualifier_id = [""]
    with pytest.raises(ValueError, match="requires nonempty"):
        TimeSeriesSet(time_series=[ts]).to_netcdf(tmp_path, series_key="header", file_naming="archive")
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("include_type", [False, True])
def test_archive_missing_both_types(header_series, tmp_path, include_type):
    ts = header_series.time_series[0]
    ts.header.value_type = None
    ts.header.time_series_type = None
    TimeSeriesSet(time_series=[ts]).to_netcdf(
        tmp_path,
        series_key="header",
        file_naming="archive",
        include_time_series_type=include_type,
    )
    path = tmp_path / "P_[]_hour-1_M.nc"
    restored = read_netcdf(path, series_key="header")
    assert restored.time_series[0].header.to_json() == ts.header.to_json()


@pytest.mark.parametrize("field", ["value_type", "time_series_type"])
def test_archive_literal_null_type_is_distinct(header_series, tmp_path, field):
    first = deepcopy(header_series.time_series[0])
    second = deepcopy(first)
    setattr(first.header, field, None)
    setattr(second.header, field, "null")
    TimeSeriesSet(time_series=[first, second]).to_netcdf(
        tmp_path,
        series_key="header",
        file_naming="archive",
        include_time_series_type=True,
    )
    paths = list(tmp_path.glob("*.nc"))
    assert len(paths) == 2
    assert {getattr(read_netcdf(path, series_key="header").time_series[0].header, field) for path in paths} == {
        None,
        "null",
    }


def test_archive_omitted_value_type_collision(header_series, tmp_path):
    first = deepcopy(header_series.time_series[0])
    second = deepcopy(first)
    first.header.value_type = None
    first.header.module_instance_id = "scalar_M"
    series = TimeSeriesSet(time_series=[first, second])
    with pytest.raises(ValueError, match="collision"):
        series.to_netcdf(tmp_path, series_key="header", file_naming="archive")
    assert not list(tmp_path.iterdir())
