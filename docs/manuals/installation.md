# Installation

The current Fewspy release supports Python 3.11–3.15.

## Install from PyPI

```console
python -m pip install fewspy
```

If you use Python 3.10, install `fewspy==2026.12.0`.

Check the installed version.

```console
python -c "import fewspy; print(fewspy.__version__)"
```

For notebook examples, use a Jupyter kernel in that same environment.
Continue with [Getting started](get_started.ipynb) for a public service or
[Authentication](authentication.md) for a protected service.

## Install from Git

The API reference describes the current `main` branch. To try changes that
are not on PyPI yet, install [Git](https://git-scm.com/install/) and run this
command in a fresh Python environment.

```console
python -m pip install git+https://github.com/d2hydro/fewspy.git@main
```

## Installation for development

Follow the [contributor setup](contribute.md#set-up-a-clone).
