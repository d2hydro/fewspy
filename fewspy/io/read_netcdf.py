import json
import os
import tempfile
import warnings
import zipfile
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pandas as pd
from netCDF4 import Dataset, num2date

from fewspy.time_series import Header, SeriesKey, TimeSeries, TimeSeriesSet


def _parse_time(time_var):
    times = num2date(time_var[:], units=time_var.units, only_use_cftime_datetimes=False)
    time_index = pd.to_datetime(times)
    time_index.name = "datetime"
    return time_index


def _get_time_step(time_index):
    deltas = time_index.to_series().diff().dropna()
    if deltas.empty:
        return {}
    first_delta = deltas.iloc[0]
    equidistant = (deltas == first_delta).all()
    if equidistant:
        return {"unit": "second", "multiplier": first_delta.total_seconds()}
    else:
        return {"unit": "nonequidistant"}


def _parse_locations(stations_var):
    stations = stations_var[:]
    if stations.ndim == 1:
        decoded = [value.decode("utf-8") if isinstance(value, bytes) else value for value in stations]
        return [value.strip() if isinstance(value, str) else "" for value in decoded]
    return [
        b"".join(char for char in row if isinstance(char, bytes)).decode("utf-8").replace("\x00", "").strip()
        for row in stations
    ]


def _read_station_metadata(ds, station_count):
    """Read optional names and coordinates in FEWS station order."""
    variables = ds.variables
    names = variables.get("station_names")
    station_names = (
        [name or None for name in _parse_locations(names)]
        if names is not None and names.dimensions[:1] == ("stations",)
        else [None] * station_count
    )
    metadata = [{"station_name": name} for name in station_names]
    for field in ("x", "y", "lat", "lon", "z"):
        variable = variables.get(field)
        if variable is not None and variable.dimensions == ("stations",):
            for station, value in zip(metadata, variable[:].tolist(), strict=True):
                station[field] = value
    return metadata


def _get_parameter_id(ds):
    parameter_ids = [var_name for var_name, var in ds.variables.items() if var.dimensions == ("time", "stations")]
    return parameter_ids


def read_netcdf_from_content(content, series_key: SeriesKey | str = SeriesKey.LOCATION_PARAMETER) -> TimeSeriesSet:
    """Read zipped NetCDF content as TimeSeriesSet."""
    series_key = SeriesKey(series_key)
    if series_key == SeriesKey.HEADER:
        result = TimeSeriesSet(time_zone=0.0)
        with zipfile.ZipFile(BytesIO(content)) as archive:
            names = [name for name in archive.namelist() if name.endswith(".nc")]
            if not names:
                raise ValueError("No NetCDF-file in content")
            for name in names:
                with Dataset("memory", memory=archive.read(name)) as ds:
                    result.time_series.extend(_read_header_dataset(ds).time_series)
        return result
    with zipfile.ZipFile(BytesIO(content)) as zf:
        nc_file_name = next((name for name in zf.namelist() if name.endswith(".nc")), None)
        if nc_file_name is None:
            raise ValueError(f"No NetCDF-file in content, with filelist {zf.namelist()}")

        # Create a temp file path without opening the file
        fd, tmp_path = tempfile.mkstemp(suffix=".nc")
        os.close(fd)  # Close the low-level file descriptor

        try:
            with Path(tmp_path).open("wb") as f:
                f.write(zf.read(nc_file_name))  # write zip contents to temp file

            result = read_netcdf(Path(tmp_path))
        finally:
            Path(tmp_path).unlink()
        return result


def read_netcdf(
    nc_file: Path,
    time_series_type: str | None = None,
    module_instance_id: str | None = None,
    series_key: SeriesKey | str = SeriesKey.LOCATION_PARAMETER,
) -> TimeSeriesSet:
    """Read the content of a NetCDF file into a fewspy TimeSeriesSet

    Args:
        nc_file (Path): path to the NetCDF file
        series_key: "location_parameter" (default) or "header". Header mode
            requires stored fewspy metadata and restores headers without overrides.
        time_series_type: Override the PI header type in location_parameter mode.
            When neither the file nor the caller supplies it, use instantaneous.
        module_instance_id: Override the module instance in location_parameter mode.

    Returns
    -------
        TimeSeriesSet: timeseries
    """
    series_key = SeriesKey(series_key)
    if series_key == SeriesKey.HEADER:
        with Dataset(nc_file, mode="r") as ds:
            return _read_header_dataset(ds)
    overrides = {}
    if time_series_type is not None:
        overrides["type"] = time_series_type
    if module_instance_id is not None:
        overrides["module_instance_id"] = module_instance_id

    time_series_set = TimeSeriesSet(time_zone=0.0)
    with Dataset(nc_file, mode="r") as ds:
        if getattr(ds, "fewspy_series_key", None) == SeriesKey.HEADER.value:
            raise ValueError("Read this NetCDF file with series_key='header'")
        time_index = _parse_time(ds.variables["time"])
        location_ids = _parse_locations(ds.variables["station_id"])
        station_metadata = None
        for parameter_id in _get_parameter_id(ds):
            var = ds.variables[parameter_id]
            stored_headers = getattr(var, "fewspy_headers", None)
            if stored_headers is not None:
                # The writer records headers in station order, including repeated IDs.
                headers = [Header.from_json(header) for header in json.loads(stored_headers)]
                if len(headers) != len(location_ids):
                    raise ValueError(f"NetCDF header count for {parameter_id} does not match stations")
                if overrides:
                    headers = [replace(header, **overrides) for header in headers]
            elif len(time_index):
                if station_metadata is None:
                    station_metadata = _read_station_metadata(ds, len(location_ids))
                    time_fields = {
                        "time_step": _get_time_step(time_index),
                        "start_date": time_index[0].to_pydatetime(),
                        "end_date": time_index[-1].to_pydatetime(),
                    }
                    if time_series_type is None:
                        warnings.warn(
                            "time_series_type is None; defaulting to 'instantaneous'. "
                            "Pass time_series_type explicitly to avoid this warning.",
                            UserWarning,
                            stacklevel=2,
                        )
                units = getattr(var, "units", None)
                miss_val = float(getattr(var, "_FillValue", float("nan")))
                headers = [
                    Header(
                        type="instantaneous" if time_series_type is None else time_series_type,
                        module_instance_id=module_instance_id,
                        location_id=location_id,
                        parameter_id=parameter_id,
                        units=units,
                        miss_val=miss_val,
                        **time_fields,
                        **metadata,
                    )
                    for location_id, metadata in zip(location_ids, station_metadata, strict=True)
                ]
            else:
                # A legacy file without timestamps has no dates for an inferred header.
                continue
            for i, header in enumerate(headers):
                data = {"value": pd.to_numeric(var[:, i].data, downcast="float")}
                events = pd.DataFrame(data=data, index=time_index)
                time_series_set.time_series.append(TimeSeries(header=header, events=events))

    return time_series_set


def _read_header_dataset(ds):
    """Reconstruct explicit headers without inferring identity from events."""
    if getattr(ds, "fewspy_series_key", None) != SeriesKey.HEADER.value:
        raise ValueError("NetCDF has no full FEWS header metadata")
    headers = json.loads(ds.fewspy_headers)
    time_index = _parse_time(ds.variables["time"])
    values = ds.variables["value"][:].filled(float("nan"))
    if len(headers) != values.shape[1]:
        raise ValueError("NetCDF header count does not match stations")
    return TimeSeriesSet(
        time_zone=0.0,
        time_series=[
            TimeSeries(
                header=Header.from_json(header),
                events=pd.DataFrame({"value": values[:, i]}, index=time_index),
            )
            for i, header in enumerate(headers)
        ],
    )
