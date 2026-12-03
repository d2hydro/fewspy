import asyncio
import logging
import ssl
import sys
from datetime import datetime
from itertools import product

import aiohttp

from fewspy.time_series import SeriesKey, TimeSeriesSet
from fewspy.utils.transformations import parameters_to_fews
from fewspy.wrappers._request import resolve_headers

if sys.version_info >= (3, 14):
    import nest_asyncio2 as nest_asyncio
else:
    import nest_asyncio

nest_asyncio.apply()

LOGGER = logging.getLogger(__name__)


def _combine_responses(responses: list[dict | None]) -> TimeSeriesSet:
    result = TimeSeriesSet()
    for response in responses:
        if not isinstance(response, dict):
            continue
        part = TimeSeriesSet.from_dict(response)
        result.time_series.extend(part.time_series)
        if result.version is None:
            result.version = part.version
        if result.time_zone is None:
            result.time_zone = part.time_zone
    return result


def _partition_ids(ids: str | list[str] | None) -> list[str | None]:
    if ids is None or isinstance(ids, str):
        return [ids]
    return list(dict.fromkeys(ids))


def _ssl_context(verify: bool | str, cert: str | tuple[str, str] | None) -> bool | ssl.SSLContext:
    if cert is None and not isinstance(verify, str):
        return verify
    if isinstance(verify, str):
        context = ssl.create_default_context(cafile=verify)
    else:
        context = (
            ssl.create_default_context() if verify else ssl._create_unverified_context()  # noqa: S323 - Honor the caller's explicit verify=False setting.
        )

    if isinstance(cert, tuple):
        context.load_cert_chain(certfile=cert[0], keyfile=cert[1])
    elif cert is not None:
        context.load_cert_chain(certfile=cert)
    return context


def _get_loop() -> asyncio.AbstractEventLoop:
    try:
        return asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        return loop


def get_time_series_async(
    url: str,
    filter_id: str | None,
    location_ids: str | list[str] | None = None,
    parameter_ids: str | list[str] | None = None,
    qualifier_ids: str | list[str] | None = None,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    thinning: int | None = None,
    document_format: str = "PI_JSON",
    omit_missing: bool = True,
    verify: bool | str = False,
    logger: logging.Logger | logging.LoggerAdapter = LOGGER,
    series_key: SeriesKey | str = SeriesKey.LOCATION_PARAMETER,
    cert: str | tuple[str, str] | None = None,
    http_headers: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    *,
    only_headers: bool = False,
    show_statistics: bool = False,
) -> TimeSeriesSet:
    """Retrieve PI JSON time series concurrently from a `/timeseries` URL.

    Split by location and parameter, retaining the full qualifier selection on
    each request. An omitted ID selection stays omitted, and an explicit
    empty ID list schedules no requests. Use UTC for search times and
    milliseconds per pixel for thinning. Request header-only and statistics
    responses with `only_headers` and `show_statistics`.

    All series in successful responses are retained. The `series_key` argument
    accepts the same values as the serial wrapper. Select DataFrame identity
    with `TimeSeriesSet.to_df()`. HTTP, transport and JSON decode failures are
    logged and skipped. Errors converting decoded PI series propagate.

    `verify` accepts a boolean or CA bundle path. `cert` accepts a client
    certificate path or a certificate/key pair. Supply either `http_headers`
    or its alias `headers`.
    """
    http_headers = resolve_headers(http_headers, headers)
    SeriesKey(series_key)
    parameters = parameters_to_fews(locals(), bool_to_string=True)
    # FEWS defaults to returning events without statistics. Keep the existing
    # query when those defaults are requested.
    for name in ("onlyHeaders", "showStatistics"):
        if parameters[name] == "False":
            del parameters[name]

    ssl_context = _ssl_context(verify=verify, cert=cert)

    async def fetch(session: aiohttp.ClientSession, location_id: str | None, parameter_id: str | None) -> dict | None:
        request_parameters = parameters.copy()
        if location_id is not None:
            request_parameters["locationIds"] = [location_id]
        if parameter_id is not None:
            request_parameters["parameterIds"] = [parameter_id]
        try:
            response = await session.request(
                method="GET",
                url=url,
                params=request_parameters,
                ssl=ssl_context,
                headers=http_headers,
            )
            response.raise_for_status()
            return await response.json()
        except Exception as err:
            logger.error("FEWS WebService request %s with parameters %s failed: %s", url, request_parameters, err)
            return None

    async def fetch_all() -> list[dict | None]:
        if qualifier_ids == []:
            return []
        selections = product(_partition_ids(location_ids), _partition_ids(parameter_ids))
        async with aiohttp.ClientSession() as session:
            return await asyncio.gather(*(fetch(session, location, parameter) for location, parameter in selections))

    return _combine_responses(_get_loop().run_until_complete(fetch_all()))
