import logging
from datetime import datetime

import requests

from fewspy.io.read_netcdf import read_netcdf_from_content
from fewspy.io.read_xml import read_xml_from_string
from fewspy.time_series import SeriesKey, TimeSeriesSet
from fewspy.utils.timer import Timer
from fewspy.utils.transformations import parameters_to_fews

from ._request import resolve_headers

LOGGER = logging.getLogger(__name__)


def get_time_series(
    url: str,
    filter_id: str | None,
    location_ids: str | list[str] | None = None,
    parameter_ids: str | list[str] | None = None,
    qualifier_ids: str | list[str] | None = None,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    thinning: int | None = None,
    only_headers: bool = False,
    omit_missing: bool = True,
    show_statistics: bool = False,
    document_format: str = "PI_JSON",
    verify: bool | str = False,
    logger: logging.Logger | logging.LoggerAdapter = LOGGER,
    series_key: SeriesKey | str = SeriesKey.LOCATION_PARAMETER,
    cert: str | tuple[str, str] | None = None,
    http_headers: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> TimeSeriesSet:
    """Retrieve a `TimeSeriesSet` from a `/timeseries` URL.

    Select IDs individually or as lists and specify search times in UTC.
    `only_headers` and `show_statistics` request header-only responses and
    available PI header statistics. `omit_missing` defaults to true. Use
    `thinning` in milliseconds per pixel.

    Read PI JSON by default, or select PI XML or PI NetCDF. `series_key` is used
    when reading PI NetCDF. A failed HTTP status returns an empty set. Transport
    and decode errors propagate.

    `verify` accepts a boolean or CA bundle path. `cert` accepts a client
    certificate path or a certificate/key pair. Supply either `http_headers`
    or its alias `headers`.
    """
    series_key = SeriesKey(series_key)
    response_kind = "Headers" if only_headers else "TimeSeries"

    # do the request
    timer = Timer(logger)
    http_headers = resolve_headers(http_headers, headers)
    parameters = parameters_to_fews(locals())
    response = requests.get(  # noqa: S113 - Preserve the existing unlimited request timeout.
        url,
        parameters,
        verify=verify,
        cert=cert,
        headers=http_headers,
    )
    timer.report(f"{response_kind} request")

    # parse the response
    if response.ok:
        logger.debug(response.url)
        if document_format == "PI_JSON":
            pi_time_series = response.json()
            time_series_set = TimeSeriesSet.from_dict(pi_time_series)
        elif document_format == "PI_XML":
            time_series_set = read_xml_from_string(response.text)
        elif document_format == "PI_NETCDF":
            time_series_set = read_netcdf_from_content(response.content, series_key=series_key)
        timer.report(f"{response_kind} parsed")
        if time_series_set.empty:
            logger.debug(f"FEWS WebService request passing empty set: {response.url}")
    else:
        logger.error(f"FEWS WebService request {response.url} responds {response.text}")
        time_series_set = TimeSeriesSet()

    return time_series_set
