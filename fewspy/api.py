"""Python interface to the Delft-FEWS PI REST Web Service."""

import logging
from datetime import datetime
from typing import Any, Literal, TypedDict

import pandas as pd
import urllib3
from geopandas import GeoDataFrame

from fewspy.auth import Auth, oauth2_from_env
from fewspy.time_series import SeriesKey, TimeSeriesSet
from fewspy.utils.timer import Timer
from fewspy.utils.url import validate_url
from fewspy.wrappers import (
    get_filters,
    get_locations,
    get_parameters,
    get_qualifiers,
    get_time_series,
    get_time_series_async,
    get_timezone_id,
)

LOGGER = logging.getLogger(__name__)

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class _RequestOptions(TypedDict):
    url: str
    verify: bool | str
    cert: str | tuple[str, str] | None
    logger: logging.Logger | logging.LoggerAdapter
    http_headers: dict[str, str] | None


class Api:
    """Connect to a Delft-FEWS PI REST service.

    Pass the service root as `url`. By default the constructor probes
    `timezoneid` and infers TLS verification from the URL scheme. Set
    `validate_endpoint=False` to skip the probe or pass `ssl_verify` to select
    verification explicitly. If `auth` is omitted, the OAuth2 environment
    configuration is used when present.
    """

    def __init__(
        self,
        url: str,
        logger: logging.Logger | logging.LoggerAdapter | None = None,
        ssl_verify: bool | str | None = None,
        validate_endpoint: bool = True,
        auth: Auth | None = None,
        cert: str | tuple[str, str] | None = None,
    ) -> None:
        self.document_format = "PI_JSON"
        self.timer = Timer(logger)
        self.cert = cert
        if validate_endpoint:
            self.url, verify = validate_url(url, cert=self.cert, ssl_verify=ssl_verify)
        else:
            if not url.endswith("/"):
                url += "/"
            self.url = url
            verify = url.startswith("https")
        self.ssl_verify = verify if ssl_verify is None else ssl_verify
        self.logger = LOGGER if logger is None else logger
        self.auth = auth if auth is not None else oauth2_from_env()

    def _request_headers(self) -> dict[str, str] | None:
        if self.auth is None:
            return None
        return self.auth.get_headers() or None

    def _request_options(self, operation: str) -> _RequestOptions:
        return {
            "url": f"{self.url}{operation}",
            "verify": self.ssl_verify,
            "cert": self.cert,
            "logger": self.logger,
            "http_headers": self._request_headers(),
        }

    def get_filters(self, filter_id: str | None = None) -> list[dict[str, Any]]:
        """Get the PI JSON filter tree as a list of dictionaries.

        Pass a FEWS filter ID to select a subtree. A missing filter list or a
        non-200 response returns an empty list. Invalid JSON raises a decode error.
        """
        return get_filters(filter_id=filter_id, **self._request_options("filters"))

    def get_locations(
        self,
        filter_id: str | None = None,
        attributes: list[str] = [],  # noqa: B006 - Preserve the existing read-only API default.
        remove_duplicates: bool = False,
        document_format: Literal["PI_JSON", "GEO_JSON"] = "GEO_JSON",
    ) -> GeoDataFrame | None:
        """Get locations indexed by `location_id`, optionally within a filter.

        Select `"GEO_JSON"` (default) or `"PI_JSON"`. Pass attribute IDs to
        include them as columns. Set `remove_duplicates=True` to keep the first
        row for each location ID.

        A non-200 response returns `None`. A successful response with no
        location records can raise an error during frame construction.
        """
        return get_locations(
            filter_id=filter_id,
            attributes=attributes,
            remove_duplicates=remove_duplicates,
            document_format=document_format,
            **self._request_options("locations"),
        )

    def get_parameters(self, filter_id: str | None = None) -> pd.DataFrame:
        """Get a DataFrame of FEWS parameters indexed by `id`.

        Pass a FEWS filter ID to restrict the result. A missing parameter list
        or a non-200 response returns an empty frame. An explicit empty list
        raises `KeyError` because it has no `uses_datum` column.
        """
        return get_parameters(filter_id=filter_id, **self._request_options("parameters"))

    def get_qualifiers(self) -> pd.DataFrame:
        """Get qualifiers indexed by `id` with `name` and `group_id` columns.

        An empty qualifier list or a non-200 response returns an empty frame.
        Invalid XML raises a parse error.
        """
        return get_qualifiers(**self._request_options("qualifiers"))

    def get_timezone_id(self) -> str:
        """Get the time-zone ID as returned by FEWS, for example `"GMT+01:00"`.

        An empty HTTP 200 body returns an empty string. A non-200 response
        raises `UnboundLocalError` after logging the response.
        """
        return get_timezone_id(**self._request_options("timezoneid"))

    def get_time_series(
        self,
        filter_id: str | None,
        location_ids: str | list[str] | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        parameter_ids: str | list[str] | None = None,
        qualifier_ids: str | list[str] | None = None,
        thinning: int | None = None,
        only_headers: bool = False,
        omit_missing: bool = True,
        show_statistics: bool = False,
        parallel: bool = False,
        document_format: str = "PI_JSON",
        series_key: SeriesKey | str = SeriesKey.LOCATION_PARAMETER,
    ) -> TimeSeriesSet:
        """Get selected FEWS series, including headers and any returned events.

        Specify an ID or a list of IDs for locations, parameters and qualifiers.
        Use `None` to omit a selection. Supply `start_time` and `end_time` in
        UTC and `thinning` in milliseconds per pixel. Set `only_headers=True`
        for headers alone and `show_statistics=True` for available PI header
        statistics. FEWS omits missing values by default.

        PI JSON is the default format. PI XML and PI NetCDF use serial
        requests even with `parallel=True`. Parallel PI JSON requests split by
        location and parameter and send the same qualifier selection with each
        request. An explicit empty ID list schedules no parallel requests.

        The result retains every returned series, including distinct qualifier
        headers. `series_key` is used when reading PI NetCDF. To choose
        DataFrame keys, pass it to `TimeSeriesSet.to_df()` separately.

        HTTP failures are logged and contribute no series. Headers with no
        events remain in the set. Serial transport and decode errors propagate.
        A malformed PI XML response raises `lxml.etree.XMLSyntaxError` in
        either mode.
        """
        series_key = SeriesKey(series_key)
        if parallel and (document_format != "PI_JSON" or self.document_format != "PI_JSON"):
            self.logger.warning("Parallel retrieval is only supported for PI_JSON")
            parallel = False
        retrieve = get_time_series_async if parallel else get_time_series
        return retrieve(
            filter_id=filter_id,
            location_ids=location_ids,
            start_time=start_time,
            end_time=end_time,
            parameter_ids=parameter_ids,
            qualifier_ids=qualifier_ids,
            thinning=thinning,
            only_headers=only_headers,
            omit_missing=omit_missing,
            show_statistics=show_statistics,
            document_format=document_format,
            series_key=series_key,
            **self._request_options("timeseries"),
        )
