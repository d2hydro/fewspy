# Time series

`Api.get_time_series()` returns a `TimeSeriesSet`. Each member has a FEWS
`header` and an `events` DataFrame with timestamps, values and flags.
`to_df()` combines reliable values into columns keyed by location and parameter
by default. Use `SeriesKey.HEADER` (or `"header"`) to keep series distinct when
they share a location and parameter but differ in their FEWS headers.
See [parallel retrieval](api.md#parallel-retrieval) for the Fewspy version
needed to retain all these series during a parallel request.

## Select series by header

This example uses two synthetic FEWS series at the same station. The qualifier
identifies an observed or an estimated water level. You can use the same
selection with a `TimeSeriesSet` from FEWS.

```python
from fewspy import SeriesKey, TimeSeriesSet

stamp = {"date": "2022-05-01", "time": "00:00:00"}
header = {
    "type": "instantaneous",
    "locationId": "station-1",
    "parameterId": "level",
    "timeStep": {"unit": "nonequidistant"},
    "startDate": stamp,
    "endDate": stamp,
    "units": "m",
}
series = TimeSeriesSet.from_dict(
    {
        "timeSeries": [
            {
                "header": {**header, "qualifierId": [qualifier]},
                "events": [{**stamp, "value": value, "flag": 0}],
            }
            for qualifier, value in [("observed", 2.5), ("estimated", 3.5)]
        ]
    }
)

frame = series.to_df(series_key=SeriesKey.HEADER)
for item in series.time_series:
    key = item.header.series_identity(SeriesKey.HEADER)
    print(item.header.qualifier_id, frame[key].iloc[0])
```

```text
['observed'] 2.5
['estimated'] 3.5
```

Header keys use seven levels in order: `module_instance_id`, `value_type`,
`location_id`, `parameter_id`, `time_series_type`, `time_step`, `qualifier_id`.
Timesteps use JSON with sorted attribute names. Qualifiers use JSON arrays that
retain order and duplicates. Both `None` and an empty qualifier list produce
`[]` in the key. Optional fields rely on what FEWS supplies. PI `type`, such as
`instantaneous`, describes the values separately from `timeSeriesType`.
With `show_statistics=True`, header statistics are available when FEWS sends them.

## Preserve headers in files

Pass the same key mode when writing and reading. This example continues with
the two series above.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from fewspy import read_netcdf, read_parquet

with TemporaryDirectory() as directory:
    out_dir = Path(directory)
    series.to_netcdf(out_dir, series_key=SeriesKey.HEADER, file_naming="archive")
    restored = read_netcdf(
        out_dir / "level_[observed]_nonequidistant_null.nc",
        series_key=SeriesKey.HEADER,
    )
    print(restored.time_series[0].header.qualifier_id)

    path = out_dir / "levels.parquet"
    series.to_parquet(path, series_key=SeriesKey.HEADER)
    print(read_parquet(path, series_key=SeriesKey.HEADER).qualifier_ids)
```

The NetCDF file contains the observed series. The Parquet file contains both.
Header mode stores complete headers with the values. Both exports use the
reliable values from `to_df()` and leave out event flags.

In the default mode, NetCDF writes one file per parameter with `{parameter_id}.nc`
as its default name. On `main`, new files preserve FEWS station headers and
available station names, coordinates and shared units. The reader also supports
older files with only station IDs, times and values. PyPI `2026.12.0` can write
files without station headers that its own reader cannot open.
[Install from Git](../manuals/installation.md#install-from-git) to use the current
NetCDF reader and writer.

On `main`, the reader warns and uses `instantaneous` when the file has no
stored PI header type and you omit `time_series_type`.
Measurement values stay numeric when their units express a duration or an
offset from a reference date. Header-mode readers require embedded headers.

In header mode, NetCDF groups locations whose other six identity fields match.
The default filenames use percent-encoded JSON components in the order
`parameter_qualifiers_timestep_valueType_moduleInstance_timeSeriesType.nc`.
For readable filenames, set `file_naming="archive"`. This uses the pattern
`<parameter>_[<qualifiers>]_<timeStep>[_<valueType>]_<moduleInstance>.nc`.
Qualifiers are joined by underscores. The timestep uses its ID if available
or a token such as `hour-1` or `nonequidistant`. A missing module instance is
written as `null`. Include the time-series type in the filename with
`include_time_series_type=True`. The reader uses the embedded headers for
identity. Choose a custom `file_template` using `{identity}` or `{parameter_id}`
if names collide or are too long.

## Read from a cache

`TimeSeriesCache` reads an immutable set of files listed in a manifest. Use it
as a context manager or call `close()` when done. Request `series_key="header"`
to keep matching full identities across files. The cache selects locations
and an inclusive time range before loading values where the file permits it.

`metadata_cache_size` defaults to 16 file entries. Set it to `0` to disable
metadata reuse. The cache validates manifest sizes and checksums when it opens
or refreshes, and validates file content on access. A successful
`refresh_if_changed()` serves new reads from the new generation. A failed
refresh leaves the prior generation usable. Publish immutable directories
with atomic manifest updates and keep files available until all readers of
that generation finish.

`Manifest.atomic_write` stores paths relative to the manifest's folder, so a
cache can be copied to another folder or platform. `Manifest.from_file` resolves
each file under the manifest's folder, whether the stored paths are relative or
absolute, and whether they use Windows or POSIX separators.

## Types and file I/O

::: fewspy.TimeSeriesSet
::: fewspy.TimeSeries
::: fewspy.SeriesKey
::: fewspy.time_series.Header
::: fewspy.time_series.Events
::: fewspy.time_series.TimeStepDict
::: fewspy.time_series.reliables
::: fewspy.read_json
::: fewspy.read_xml
::: fewspy.read_netcdf
::: fewspy.read_parquet
::: fewspy.write_netcdf
::: fewspy.cache.TimeSeriesCache
::: fewspy.cache.Manifest
