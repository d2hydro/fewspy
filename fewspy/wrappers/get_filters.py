import logging
from typing import Any

import requests

from ..utils.timer import Timer
from ..utils.transformations import parameters_to_fews
from ._request import resolve_headers

LOGGER = logging.getLogger(__name__)


def get_filters(
    url: str,
    filter_id: str | None = None,
    document_format: str = "PI_JSON",
    verify: bool | str = False,
    logger: logging.Logger | logging.LoggerAdapter = LOGGER,
    cert: str | tuple[str, str] | None = None,
    http_headers: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Return the PI JSON filter tree from a `/filters` URL.

    Pass `filter_id` to select a subtree. Use the default `"PI_JSON"` format.
    If FEWS omits the filter list or responds with a non-200 status, return an
    empty list.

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

    timer.report("Filters request")

    # parse the response
    result = []
    if response.status_code == 200:
        data = response.json()
        if "filters" in data:
            result = data["filters"]
        timer.report("Filters parsed")
    else:
        logger.error(f"FEWS Server responds {response.text}")

    return result
