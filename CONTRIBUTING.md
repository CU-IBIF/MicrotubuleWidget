# Contributing to MicrotubuleWidget

MicrotubuleWidget follows [PSFWidget's conventions](https://github.com/CU-IBIF/PSFWidget/blob/main/CONTRIBUTING.md)
(layout, checks, requirement markers, anomaly handling, releases). The
differences are listed here.

## Development setup

Python 3.12 or newer. PSFWidget is installed with the package (pinned in
`pyproject.toml`).

```bash
git clone https://github.com/CU-IBIF/MicrotubuleWidget.git
cd MicrotubuleWidget
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install -e ".[dev]"
pre-commit install
```

To work on both projects at once, install your PSFWidget checkout over the
pinned one: `python -m pip install -e ../PSFWidget`. `tests/test_compat.py`
then tells you whether that version is in the supported range.

## Checks

CI runs these on every pull request; run them before pushing:

```bash
ruff check .
ruff format --check .
mypy
python tools/traceability.py --check
python tools/check_licenses.py
python -m pytest --cov
```

## Conventions

- **Headless core.** All analysis logic lives outside the CLI and napari
  layers (docs/PLAN.md §4).
- **PSFWidget public API only.** Use only PSFWidget's public API: the
  modules in its `tools/build_api_docs.py` (`PUBLIC_MODULES`), names without a
  leading underscore. If you need something private there, ask for it on
  PSFWidget, and list what you use in [docs/PSFWIDGET_API.md](docs/PSFWIDGET_API.md)
  (decision D-01).
- **Requirement markers.** Tests that verify a requirement carry
  `@pytest.mark.req("ID", ...)`; unknown IDs fail collection.
- **Requirements change together.** A change to a requirement updates
  `docs/PLAN.md`, the table in `docs/VV_PLAN.md` §4.1, and the regenerated
  `docs/traceability.csv` (`python tools/traceability.py`) in one pull request.
- **Ground truth from the generator.** Accuracy and selection tests use
  `microtubulewidget.synthetic` with fixed seeds; real images are listed in
  `tests/data/manifest.json` and never committed (see `tests/data/README.md`).
- **Tracked metrics.** Any change to how a tracked metric is computed needs
  the change-control step in docs/VV_PLAN.md §8.
