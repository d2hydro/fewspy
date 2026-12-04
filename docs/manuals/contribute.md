# Contribute

## Set up a clone

On Windows or Linux, install [Git](https://git-scm.com/install/) and
[Pixi](https://pixi.prefix.dev/latest/installation/). Clone the repository
and install the locked development environment. To submit changes from a fork,
use your fork's clone URL.

```console
git clone https://github.com/d2hydro/fewspy.git
cd fewspy
pixi install --locked
pixi run pre-commit install
```

Pixi installs Python 3.14, the development dependencies and Fewspy in editable
mode.

## Run the offline checks

```console
pixi run lint
pixi run tests
```

The lint hooks can fix files. Review any edits and rerun lint. The default tests
use a local HTTP emulator for the six public `Api` operations and skip cases
that need a Hydrobase recording or live credentials. To run just the emulator
tests, use `pixi run pytest tests/hydrobase_replay_test.py`.

## Check current dependencies

**Weekly dependency check** resolves a fresh Pixi lockfile for `main` every
Monday at 08:15 Amsterdam time. Windows and Linux use that same lockfile to
install clean environments and run lint, the offline tests, and the package
build. Download the `pixi-lock` artifact from the run, including when a check
fails after resolution.

To run it manually, open **Actions → Weekly dependency check → Run workflow**
and select `main`.

After both platforms pass, a changed lockfile goes into a PR from
`automation/weekly-pixi-lock`. Later runs update the same PR. GitHub squashes
the PR after the required checks and reviews pass.

### Configure automatic lockfile updates

Install a GitHub App for this repository with **Contents** and **Pull requests**
set to **Read and write**. Store its client ID in the Actions variable
`PIXI_LOCK_APP_CLIENT_ID` and its private key in the Actions secret
`PIXI_LOCK_APP_PRIVATE_KEY`.

Enable **Allow auto-merge** and **Allow squash merging** in the repository
settings. In an active ruleset for `main`, require the GitHub Actions checks
**Fewspy PR checks** and **Build MkDocs**, and require branches to be up to
date before merging. Apply the ruleset to the App as well. Existing review
requirements also apply to the lockfile PR.

## Maintain the conda-forge package

[Issue #65](https://github.com/d2hydro/fewspy/issues/65) tracks the first
conda-forge release. Submit the initial recipe to
[staged-recipes](https://conda-forge.org/docs/maintainer/adding_pkgs/) from
an authorized fork. Once accepted, maintain the recipe in the
conda-forge feedstock.

Fewspy releases continue to go to PyPI. The
[conda-forge version bot](https://conda-forge.org/docs/maintainer/updating_pkgs/#how-does-regro-cf-autotick-bot-create-automatic-version-updates)
opens feedstock pull requests when it detects new PyPI source distributions.
Check the source hash, Python bounds and runtime dependencies against the
release, then merge when the feedstock checks pass. Conda-forge builds and
publishes the package from the feedstock.

For the first release, try `pixi add fewspy` in a clean Pixi project with
conda-forge configured and `conda install -c conda-forge fewspy` in a clean
Conda environment on Windows and Linux. Confirm the installed version and run
the feedstock's offline smoke test before adding the install commands and
version badge to the shared README and installation guide.

## Run live Hydrobase checks

These checks use the public [Hydrobase PI REST service](https://www.hydrobase.nl/fews/nzv/FewsWebServices/rest/fewspiservice/v1/timezoneid)
over HTTPS. No credentials are required.

```console
pixi run pytest tests --live-hydrobase -m hydrobase
```

The **Tests (Coverage)** workflow also offers a **Run the live FEWS integration
tests** option when dispatched manually.

### Refresh Hydrobase reference data

Capture into a new directory. If you have a previous recording, compare it
with the new one before testing the new recording offline.

```console
pixi run python tests/hydrobase_replay.py record .tmp/hydrobase-new
pixi run python tests/hydrobase_replay.py compare .tmp/hydrobase-current .tmp/hydrobase-new
pixi run pytest tests --hydrobase-snapshot .tmp/hydrobase-new -m hydrobase
```

Replace `.tmp/hydrobase-current` with the previous recording's directory.
The recorder uses [the tracked request list](https://github.com/d2hydro/fewspy/blob/main/tests/hydrobase/requests.json)
and saves the original response bodies, headers, and an index with capture
timestamps, HTTP statuses and SHA-256 checksums. Review differences against
the expected service behavior before adopting a recording. Keep captures in
the Git-ignored `.tmp/` directory and confirm redistribution rights and
attribution before sharing them.

## Test your own FEWS service

Use [the example environment file](https://github.com/d2hydro/fewspy/blob/main/.env.development.example)
to set the service URL and the variables for your authentication method in
`.env.development`. Tests look first in the process environment, then in
`.env.development`, then in `.env`. If multiple methods are configured, the
live test uses an enabled bearer token first, then Basic, then OAuth2.

```console
pixi run pytest tests --live-fews -m fews_service
```

The metadata checks exercise the time zone, filters, locations, parameters
and qualifiers. To also check time series, supply a location ID, parameter ID
and ISO 8601 start and end times with known data. Add a filter or qualifier
when the service requires one.

For the focused OAuth2 and temporary bearer-token integration tests, run
`pixi run pytest --live-oauth tests/oauth2_integration_test.py` with the relevant credentials.

## Build the documentation

Edit the root `README.md` to update the introduction shared by GitHub, PyPI
and the documentation homepage. MkDocs reads it directly as `index.md` during
build and serve; no copy in `docs/` is needed. README links use absolute URLs
so they also work on PyPI.

In an activated Python virtual environment, install the documentation
dependencies and run the same strict build as GitHub Actions.

```console
python -m pip install -r requirements-docs.txt
python -m mkdocs build --strict
```

Use `python -m mkdocs serve --strict` to preview navigation and examples locally.
Notebook cells are rendered with their saved source. Run live cells yourself
with a configured service, or use the emulator for offline checks.
