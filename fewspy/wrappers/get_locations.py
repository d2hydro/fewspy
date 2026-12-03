import logging
from typing import Literal

import geopandas as gpd
import requests

from ..utils.conversions import (
    attributes_to_array,
    camel_to_snake_case,
    geo_datum_to_crs,
    xy_array_to_point,
)
from ..utils.timer import Timer
from ..utils.transformations import parameters_to_fews
from ._request import resolve_headers

LOGGER = logging.getLogger(__name__)


def get_locations(
    url: str,
    filter_id: str | None = None,
    document_format: Literal["GEO_JSON", "PI_JSON"] = "GEO_JSON",
    attributes: list[str] = [],  # noqa: B006 - Preserve the existing read-only API default.
    verify: bool | str = False,
    logger: logging.Logger | logging.LoggerAdapter = LOGGER,
    remove_duplicates: bool = False,
    cert: str | tuple[str, str] | None = None,
    http_headers: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> gpd.GeoDataFrame | None:
    """Get locations from a `/locations` URL as a GeoDataFrame indexed by `location_id`.

    Select `"GEO_JSON"` (default) or `"PI_JSON"`, optionally with a FEWS filter
    ID. Request columns by attribute ID and set `remove_duplicates=True` to keep
    the first row for each location ID. A non-200 response returns `None`.

    `verify` accepts a boolean or CA bundle path. `cert` accepts a client
    certificate path or a certificate/key pair. Supply either `http_headers`
    or its alias `headers`.
    """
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
    timer.report("Locations request")

    # parse the response
    if response.status_code == 200:
        if document_format not in ("PI_JSON", "GEO_JSON"):
            raise ValueError(f"Reading document_format {document_format} not implemented")
        data = response.json()
        if document_format == "PI_JSON":
            gdf = gpd.GeoDataFrame(data["locations"], geometry=gpd.GeoSeries())
        else:
            gdf = gpd.GeoDataFrame.from_features(data, crs="4326")
            if "crs" in data:
                target_epsg = data["crs"]["properties"]["code"]
                if target_epsg != 4326:
                    gdf = gdf.to_crs(f"EPSG:{target_epsg}")

        gdf.columns = [camel_to_snake_case(i) for i in gdf.columns]
        if remove_duplicates:
            gdf.drop_duplicates(subset="location_id", inplace=True, ignore_index=True)
        gdf.set_index("location_id", inplace=True)

        if document_format == "PI_JSON":
            gdf["geometry"] = xy_array_to_point(gdf[["x", "y"]].values)
            gdf.crs = geo_datum_to_crs(data["geoDatum"])

        # handle attributes
        if attributes:
            gdf.loc[:, attributes] = attributes_to_array(gdf["attributes"].values, attributes)
        gdf.drop(columns=["attributes"], inplace=True)
        timer.report("Locations parsed")

        return gdf
    else:
        logger.error(f"FEWS Server responds {response.text}")
