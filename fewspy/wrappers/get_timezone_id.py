import logging

import requests

from ..utils.timer import Timer
from ..utils.transformations import parameters_to_fews
from ._request import resolve_headers

LOGGER = logging.getLogger(__name__)


def get_timezone_id(
    url: str,
    filter_id: str | None = None,
    document_format: str = "PI_JSON",
    verify: bool | str = False,
    logger: logging.Logger | logging.LoggerAdapter = LOGGER,
    cert: str | tuple[str, str] | None = None,
    http_headers: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> str:
    """Get the response text from a `/timezoneid` URL.

    The wrapper forwards the legacy `filter_id` and `document_format` options.
    An empty HTTP 200 response returns an empty string. A non-200 response
    raises `UnboundLocalError` after logging the response.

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
    timer.report("Timezone request")

    # parse the response
    if response.status_code == 200:
        result = response.text
        timer.report("Timezone parsed")
    else:
        logger.error(f"FEWS Server responds {response.text}")

    return result
