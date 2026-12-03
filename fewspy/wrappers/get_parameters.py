import logging

import pandas as pd
import requests

from ..utils.conversions import camel_to_snake_case
from ..utils.timer import Timer
from ..utils.transformations import parameters_to_fews
from ._request import resolve_headers

LOGGER = logging.getLogger(__name__)
COLUMNS = [
    "id",
    "name",
    "parameter_type",
    "unit",
    "display_unit",
    "uses_datum",
    "parameter_group",
]


def get_parameters(
    url: str,
    filter_id: str | None = None,
    document_format: str = "PI_JSON",
    verify: bool | str = False,
    logger: logging.Logger | logging.LoggerAdapter = LOGGER,
    cert: str | tuple[str, str] | None = None,
    http_headers: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> pd.DataFrame:
    """Get FEWS parameters from a `/parameters` URL as a DataFrame indexed by `id`.

    Pass `filter_id` to restrict the result and use the default `"PI_JSON"`
    format. An absent parameter list or a non-200 response returns an empty
    frame. An explicit empty list raises `KeyError`.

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

    timer.report("Parameters request")

    # parse the response
    df = pd.DataFrame(columns=COLUMNS)
    if response.status_code == 200:
        data = response.json()
        if "timeSeriesParameters" in data:
            df = pd.DataFrame(data["timeSeriesParameters"])
            df.columns = [camel_to_snake_case(i) for i in df.columns]
            df["uses_datum"] = df["uses_datum"] == "true"
            timer.report("Parameters parsed")
    else:
        logger.error(f"FEWS Server responds {response.text}")

    df.set_index("id", inplace=True)

    return df
