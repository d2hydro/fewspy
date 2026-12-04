# Installation

Fewspy `2026.12.0` supports Python 3.10–3.14. In your Python environment,
install Fewspy and its dependencies from PyPI.

```console
python -m pip install fewspy
```

Check the installed version.

```console
python -c "import fewspy; print(fewspy.__version__)"
```

For notebook examples, use a Jupyter kernel in that same environment.
Continue with [Getting started](get_started.ipynb) for a public service or
[Authentication](authentication.md) for a protected service.

## Install from Git

The API reference describes the current `main` branch, which supports Python
3.11–3.15. PyPI release `2026.12.0` predates the fixes for preserving all series in parallel
retrieval and for reading and writing NetCDF in the default mode. To use
these fixes, install [Git](https://git-scm.com/install/) and run this command
in a fresh Python environment.

```console
python -m pip install git+https://github.com/d2hydro/fewspy.git@main
```

## Installation for development

Follow the [contributor setup](contribute.md#set-up-a-clone).
