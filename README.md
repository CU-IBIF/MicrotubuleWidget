# MicrotubuleWidget

MicrotubuleWidget is a resolution check on a biological sample, built to
work alongside [PSFWidget](https://github.com/CU-IBIF/PSFWidget). From 3D
confocal and super-resolution stacks of a standard BPAE cell slide (DAPI,
Texas Red-X phalloidin, anti-tubulin with BODIPY FL) it:

- segments microtubules in 3D and keeps only single, isolated, in-focus,
  **unsaturated** microtubules with enough signal, giving a reason for every
  rejection; a reviewer can include or exclude segments by hand;
- measures their **lateral and axial width** (FWHM) along each segment and
  reports the field average with its confidence interval;
- compares **confocal and super-resolution** on the same field and the same
  microtubules (Zeiss LSM 980 / Airyscan, Nikon AX R / NSPARC, Yokogawa
  CSU-X1 / Live-SR) as an improvement factor, and compares instruments;
- compares widths with those **predicted** from the theoretical PSF and with
  the **bead PSF** measured by PSFWidget on the same configuration;
- tracks every metric on Levey-Jennings charts with Westgard rules and writes
  field, pair, trend, and comparison reports (HTML, PDF, CSV, XLSX), with
  unattended runs, approvals, and GLP records.

It has a napari GUI, a command-line interface (`mtwidget`), and a Python API,
in the same style as PSFWidget, on which it builds.

> **Status:** M1–M6 are built and tested on synthetic data; the validation
> studies (VAL-01 … VAL-09) wait for the facility's reference images and
> staff. Not yet released. See [docs/STATUS.md](docs/STATUS.md) and the open
> questions in [PLAN §8](docs/PLAN.md#8-open-questions-for-stakeholders).

## Quick start

```bash
python -m pip install "microtubulewidget[napari] @ git+https://github.com/CU-IBIF/MicrotubuleWidget.git"
mtwidget selftest                       # checks the installation (IQ/OQ record)
napari                                  # Plugins → MicrotubuleWidget
mtwidget analyze cells.czi --profile lsm980-mt.toml --out results/ --report html
mtwidget pair confocal.czi airyscan.czi --profile lsm980-mt.toml --db mt.sqlite
```

```python
from microtubulewidget.api import analyze_file

field = analyze_file("cells.czi", profile="lsm980-mt.toml")
print(field.result.status, field.result.lateral.mean, "nm")
```

### Upgrading

Close napari, then in the same environment:

```bash
python -m pip install --upgrade "microtubulewidget[napari] @ git+https://github.com/CU-IBIF/MicrotubuleWidget.git"
mtwidget selftest
```

This also updates PSFWidget to the commit MicrotubuleWidget is pinned to. If
the self-test reports an incompatible PSFWidget, run
`python -m pip uninstall -y microtubulewidget psfwidget` and install again.
For validated (QC) installations, see
[manual §2.1](docs/manual/USER_MANUAL.md#21-upgrading-an-existing-installation).

## Documentation

| Document | For |
|---|---|
| [User manual](docs/manual/USER_MANUAL.md) | GUI, CLI, Python API, profiles, results, comparisons, tracking, reports, automation, GLP |
| [Acquisition SOP (draft)](docs/manual/ACQUISITION_SOP.md) | How to image the BPAE slide on each instrument pair |
| [Example profiles (draft)](examples/profiles/README.md) | Profiles for the three instrument pairs |
| API reference | `python tools/build_api_docs.py` (published to GitHub Pages from `main`) |
| [Status and outstanding items](docs/STATUS.md) | What is done and what is waiting on whom |
| [Project plan](docs/PLAN.md) | Scope, stakeholders and user needs, requirements, architecture, tasks, milestones, decisions, open questions, risks |
| [Measurement method](docs/METHOD.md) | What a microtubule width measures, the labelled-microtubule model, predicted widths, pipeline, limits |
| [V&V plan](docs/VV_PLAN.md) | How each requirement is verified and each user need validated |
| [Validation protocols (drafts)](docs/validation/protocols/README.md) | VAL-01 … VAL-09, the GUI test script, and the synthetic accuracy study |
| [Traceability matrix](docs/traceability.csv) | Requirement → user needs → verification methods → activities |
| [Release checklist](docs/RELEASE_CHECKLIST.md) | Steps around a release; validated dependency pins in `requirements/` |
| [PSFWidget API used](docs/PSFWIDGET_API.md) | Which PSFWidget functions are used, and upstream requests |
| [Licence audit](docs/LICENSE_AUDIT.md) | Licences of all dependencies |
| [CONTRIBUTING](CONTRIBUTING.md) | Developer setup, checks, conventions |

## Development

```bash
python -m pip install -e ".[dev]"
pre-commit install
python -m pytest                                   # GUI tests need ".[gui-test]" and a display
```

A synthetic field to try:

```python
import numpy as np
from microtubulewidget.synthetic import make_microtubule_field, optics_from_theory

optics = optics_from_theory("confocal", 488, 515, 1.40, 1.518, pinhole_au=1.0)
field = make_microtubule_field(np.random.default_rng(0), optics=optics, n_bundles=2)
print(field.data.shape, field.truth.lateral_fwhm_nm)  # (24, 384, 384) ~180 nm
```

## License

MIT. See [LICENSE](LICENSE).
