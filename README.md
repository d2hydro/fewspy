# Fewspy

Fewspy is a Python client for the [Delft-FEWS PI REST Web Service](https://fewsdocs.deltares.nl/webservices/rest-api/v1/). Use it to discover filters, locations and parameters, retrieve time series, and work with the results in pandas or GeoPandas.

```console
python -m pip install fewspy
```

This example needs HTTPS access to the public Hydrobase service in the URL below. Hydrobase requires no credentials.

```python
from fewspy import Api

api = Api("https://www.hydrobase.nl/fews/nzv/FewsWebServices/rest/fewspiservice/v1/")
filters = api.get_filters()
print([item["id"] for item in filters])
```

`get_filters()` returns a list of dictionaries representing the FEWS filter tree. For another service, use its PI REST root URL and the credentials provided by its administrator.

[Installation](https://d2hydro.github.io/fewspy/manuals/installation/) ·
[Authentication](https://d2hydro.github.io/fewspy/manuals/authentication/) ·
[Tutorials](https://d2hydro.github.io/fewspy/manuals/get_started/) ·
[API reference](https://d2hydro.github.io/fewspy/reference/api/) ·
[Contributing](https://d2hydro.github.io/fewspy/manuals/contribute/)

## Contributors

Fewspy is maintained by [D2Hydro](https://d2hydro.nl/), with active
contributions from [Hoogheemraadschap Hollands Noorderkwartier](https://www.hhnk.nl/)
and BKGIS.

Together, we continue to improve open-source access to Delft-FEWS data.
