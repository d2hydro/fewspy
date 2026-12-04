# Authentication

Ask your service administrator for the HTTPS root URL of the Delft-FEWS PI REST
service and the credentials for its authentication method. Each example uses
the same placeholder service URL and requires access to `timezoneid`. Replace
the URL and credential placeholders with values for your service.

## HTTP Basic

Use the username and password issued for the FEWS service.

```python
from fewspy import Api, BasicAuth

url = "https://fews.example.org/FewsWebServices/rest/fewspiservice/v1/"
api = Api(url, auth=BasicAuth("<username>", "<password>"))
```

## Existing bearer token

Use a valid access token issued for the FEWS service.

```python
from fewspy import Api, BearerTokenAuth

url = "https://fews.example.org/FewsWebServices/rest/fewspiservice/v1/"
api = Api(url, auth=BearerTokenAuth("<access-token>"))
```

## OAuth2 client credentials

You need access to the identity provider's token endpoint as well as the FEWS
service. Obtain the token URL, client ID, client secret, and FEWS scope from
your administrator. The identity provider must accept the client credentials
via HTTP Basic on the token request. Fewspy caches the access token and renews
it before expiration.

```python
from fewspy import Api, OAuth2ClientCredentialsAuth

url = "https://fews.example.org/FewsWebServices/rest/fewspiservice/v1/"
auth = OAuth2ClientCredentialsAuth(
    token_url="https://identity.example.org/oauth2/token",
    client_id="<client-id>",
    client_secret="<client-secret>",
    scope="<fews-scope>",
)
api = Api(url, auth=auth)
```

### OAuth2 from environment variables

Set the following four OAuth2 variables in the process environment. If you use
a `.env` file, save it in the working directory and keep it out of version
control. The example uses `FEWSPY_FEWS_URL` to store the service URL separately.

```dotenv
FEWSPY_FEWS_URL=https://fews.example.org/FewsWebServices/rest/fewspiservice/v1/
FEWSPY_OAUTH2_TOKEN_URL=https://identity.example.org/oauth2/token
FEWSPY_OAUTH2_CLIENT_ID=<client-id>
FEWSPY_OAUTH2_CLIENT_SECRET=<client-secret>
FEWSPY_OAUTH2_SCOPE=<fews-scope>
```

To load the file, install the optional `python-dotenv` package in your Python
environment.

```console
python -m pip install python-dotenv
```

```python
import os

from dotenv import load_dotenv

from fewspy import Api

load_dotenv(".env")
url = os.environ["FEWSPY_FEWS_URL"]
api = Api(url)
```

`Api(url)` detects the OAuth2 settings when `FEWSPY_OAUTH2_TOKEN_URL` is set.
An explicit `auth` argument takes precedence. The [authentication reference](../reference/api.md#authentication)
lists the optional token certificate, verification and timeout settings. For a
certificate or CA bundle used by the FEWS service itself, set `cert` or
`ssl_verify` on `Api`.

## Verify the connection

Run this in the same session after creating `api` with any of the methods above.

```python
print(api.get_timezone_id())
```

A successful call prints the FEWS time-zone ID as a string, for example
`GMT+01:00`. You can then use this client for the operations in
[Getting started](get_started.ipynb), using the IDs and date range for your
own service.
