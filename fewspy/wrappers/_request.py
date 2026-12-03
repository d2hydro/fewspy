def resolve_headers(http_headers: dict[str, str] | None, headers: dict[str, str] | None) -> dict[str, str] | None:
    if http_headers is not None and headers is not None:
        raise ValueError("Use either http_headers or headers, not both")
    return headers if http_headers is None else http_headers
