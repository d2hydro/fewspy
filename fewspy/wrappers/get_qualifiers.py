import logging
from xml.etree import ElementTree

import pandas as pd
import requests

from ..utils.timer import Timer
from ._request import resolve_headers

NS = "{http://www.wldelft.nl/fews/PI}"
LOGGER = logging.getLogger(__name__)
COLUMNS = ["id", "name", "group_id"]


def _element_to_tuple(qualifier_element: ElementTree.Element) -> tuple:
    """
    Parses a qualifier element to a tuple

    Args:
        qualifier_element (xml.etree.ElementTree.Element): ET.Element with
        Delft-FEWS qualifier tags.

    Returns
    -------
        tuple: qualifier properties (id, name, group_id). If not present they
        will be None.

    """

    def __get_text(element):
        if element is not None:
            return element.text
        else:
            return element

    ident = qualifier_element.get("id")
    name = __get_text(next(qualifier_element.iter(tag=f"{NS}name"), None))
    group_id = __get_text(next(qualifier_element.iter(tag=f"{NS}groupId"), None))

    return (ident, name, group_id)


def get_qualifiers(
    url: str,
    verify: bool | str = False,
    logger: logging.Logger | logging.LoggerAdapter = LOGGER,
    cert: str | tuple[str, str] | None = None,
    http_headers: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> pd.DataFrame:
    """Read PI XML qualifiers from a `/qualifiers` URL.

    The frame is indexed by `id` with `name` and `group_id` columns. An empty
    qualifier list or a non-200 response returns an empty frame.

    `verify` accepts a boolean or CA bundle path. `cert` accepts a client
    certificate path or a certificate/key pair. Supply either `http_headers`
    or its alias `headers`.
    """
    # do the request
    timer = Timer(logger)
    http_headers = resolve_headers(http_headers, headers)
    response = requests.get(url, verify=verify, cert=cert, headers=http_headers)  # noqa: S113 - Preserve existing request timeout/TLS behavior.
    timer.report("Qualifiers request")

    # parse the response
    if response.status_code == 200:
        # Retain the existing XML parser and accepted FEWS response semantics.
        tree = ElementTree.fromstring(response.content)  # noqa: S314
        qualifiers_tree = list(tree.iter(tag=f"{NS}qualifier"))
        qualifiers_tuple = (_element_to_tuple(i) for i in qualifiers_tree)
        df = pd.DataFrame(qualifiers_tuple, columns=COLUMNS)
        timer.report("Qualifiers parsed")
    else:
        logger.error(f"FEWS Server responds {response.text}")
        df = pd.DataFrame(columns=COLUMNS)
    df.set_index("id", inplace=True)

    return df
