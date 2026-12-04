# API reference

`Api` takes the service root URL. The [authentication guide](../manuals/authentication.md)
shows how to connect to a protected service.

## Parallel retrieval

On `main`, `Api.get_time_series()` with `parallel=True` retains every returned
PI JSON series, including series with different qualifiers for the same location
and parameter. PyPI `2026.12.0` can drop series in this case. Use the default
serial retrieval or [install from Git](../manuals/installation.md#install-from-git).

::: fewspy.Api

## Authentication

::: fewspy.Auth
::: fewspy.BasicAuth
::: fewspy.BearerTokenAuth
::: fewspy.OAuth2ClientCredentialsAuth
::: fewspy.oauth2_from_env

## Time series and wrappers

- [Series identity, conversion and file I/O](timeseries.md)
- [Low-level FEWS operations](wrappers.md)

