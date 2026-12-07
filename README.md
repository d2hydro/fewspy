# Fewspy

[![Tests](https://github.com/d2hydro/fewspy/actions/workflows/test-cov.yml/badge.svg?branch=main&event=push)](https://github.com/d2hydro/fewspy/actions/workflows/test-cov.yml?query=branch%3Amain+event%3Apush)
[![Coverage](https://codecov.io/gh/d2hydro/fewspy/branch/main/graph/badge.svg)](https://codecov.io/gh/d2hydro/fewspy)
[![PyPI](https://img.shields.io/pypi/v/fewspy)](https://pypi.org/project/fewspy/)
[![Python versions](https://img.shields.io/pypi/pyversions/fewspy)](https://pypi.org/project/fewspy/)
[![License](https://img.shields.io/pypi/l/fewspy)](https://github.com/d2hydro/fewspy/blob/main/LICENSE)
[![Documentation](https://github.com/d2hydro/fewspy/actions/workflows/docs.yml/badge.svg?branch=main&event=push)](https://d2hydro.github.io/fewspy/)

Fewspy is a Python client for the [Delft-FEWS PI REST Web Service](https://fewsdocs.deltares.nl/webservices/rest-api/v1/). Use it to discover filters, locations and parameters, retrieve time series, work with the results in pandas or GeoPandas, and export them to NetCDF or Parquet.

## Installation

Use Python 3.11–3.15 with the current release.

```console
python -m pip install fewspy
```

## Example

This example needs HTTPS access to the public Hydrobase service in the URL below. Hydrobase requires no credentials.

```python
from fewspy import Api

api = Api("https://www.hydrobase.nl/fews/nzv/FewsWebServices/rest/fewspiservice/v1/")
filters = api.get_filters()
print([item["id"] for item in filters])
```

`get_filters()` returns a list of dictionaries representing the FEWS filter tree. For another service, use its PI REST root URL and the credentials provided by its administrator.

## Documentation

[Installation](https://d2hydro.github.io/fewspy/manuals/installation/) ·
[Authentication](https://d2hydro.github.io/fewspy/manuals/authentication/) ·
[Tutorials](https://d2hydro.github.io/fewspy/manuals/get_started/) ·
[API reference](https://d2hydro.github.io/fewspy/reference/api/) ·
[Contributing](https://d2hydro.github.io/fewspy/manuals/contribute/)

## License

Fewspy is available under the [MIT license](https://github.com/d2hydro/fewspy/blob/main/LICENSE).

## Contributors

Fewspy is maintained by [D2Hydro](https://d2hydro.nl/), with active
contributions from [Hoogheemraadschap Hollands Noorderkwartier](https://www.hhnk.nl/)
and BKGIS.

Together, we continue to improve open-source access to Delft-FEWS data.
