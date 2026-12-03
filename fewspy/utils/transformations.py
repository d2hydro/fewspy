from .conversions import datetime_to_fews_str, snake_to_camel_case

DATETIME_KEYS = ["start_time", "end_time"]
API_KEYS = [
    "document_format",
    "document_version",
    "end_time",
    "filter_id",
    "include_location_relations",
    "location_ids",
    "only_headers",
    "omit_missing",
    "parameter_ids",
    "qualifier_ids",
    "attributes",
    "show_statistics",
    "start_time",
    "thinning",
]


def flatten_list(list_of_lists: list) -> list:
    """
    Flattens a list of lists

    Args:
        list_of_lists (list): List of lists

    Returns
    -------
        list: flattened list

    """
    return [i for j in list_of_lists for i in j]


def parameters_to_fews(parameters: dict, bool_to_string=False) -> dict:
    """
    Prepare Python API dictionary for FEWS API request

    Args:
        parameters (dict): parameters passed by Python API

    Returns
    -------
        dict: parameters prepard for FEWS API request

    """

    def _convert_kv(k: str, v):
        if k in DATETIME_KEYS and v is not None:
            v = datetime_to_fews_str(v)
        elif k == "attributes":
            k = "show_attributes"
            v = True
        k = snake_to_camel_case(k)

        if bool_to_string and (type(v) is bool):
            v = str(v)

        return k, v

    args = (_convert_kv(key, value) for key, value in parameters.items() if key in API_KEYS)
    return {key: value for key, value in args if value is not None}
