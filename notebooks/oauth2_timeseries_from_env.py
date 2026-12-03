# %% [markdown]
# # Retrieve time series using OAuth2 from the environment
#
# Load the FEWS URL and OAuth2 settings into the process as described in the
# [authentication guide](https://d2hydro.github.io/fewspy/manuals/authentication/#oauth2-from-environment-variables).
# You need HTTPS access to both the configured FEWS service and the token
# endpoint. Use IDs and a UTC time window with data in that FEWS service.
#
# %%
import os
from datetime import datetime

from fewspy import Api, SeriesKey

api = Api(os.environ["FEWSPY_FEWS_URL"])
series = api.get_time_series(
    filter_id=os.getenv("FEWSPY_FEWS_FILTER_ID") or None,
    location_ids=os.environ["FEWSPY_FEWS_LOCATION_ID"],
    parameter_ids=os.environ["FEWSPY_FEWS_PARAMETER_ID"],
    qualifier_ids=os.getenv("FEWSPY_FEWS_QUALIFIER_ID") or None,
    start_time=datetime.fromisoformat(os.environ["FEWSPY_FEWS_START_TIME"].replace("Z", "+00:00")),
    end_time=datetime.fromisoformat(os.environ["FEWSPY_FEWS_END_TIME"].replace("Z", "+00:00")),
)

if series.empty:
    print("No values for this selection.")
else:
    print(series.to_df(series_key=SeriesKey.HEADER).head())
