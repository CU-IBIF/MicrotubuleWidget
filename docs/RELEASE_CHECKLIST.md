# Release Checklist (T8.3, NFR-13, QA-07)

Follow this for every release that will be used for QC records (v1.0.0 and
later). Tick each item in the release's pull request or issue. It follows
PSFWidget's checklist; the differences are the PSFWidget pin and PyPI.

## Before tagging

- [ ] All milestone tasks for the release are done or explicitly deferred in `docs/STATUS.md`.
- [ ] No open `anomaly` issue of severity Critical or Major, or a signed risk acceptance for each (VV_PLAN §6).
- [ ] CI is green on `main`: lint, types, traceability, licences, API reference, packages, tests on Windows, macOS, and Linux (Python 3.12–3.14), and GUI. For now, Linux and GUI tests run only when the *CI* workflow is started by hand.
- [ ] Validation records for this release are complete and signed (VV_PLAN §7; `docs/validation/`).
- [ ] Changes to how any **tracked metric** is computed (widths, corrected widths, improvement factors, ratios to predictions) are listed in `CHANGELOG.md` with their expected effect on Levey-Jennings charts (VV_PLAN §8).
- [ ] **PSFWidget:** the pinned commit in `pyproject.toml` (or, once PSFWidget is released, the version range) is the one the validation used; `SUPPORTED` in `microtubulewidget/compat.py` covers it; `docs/PSFWIDGET_API.md` names the pin. The report-only CI job against PSFWidget `main` shows any coming break.
- [ ] `CHANGELOG.md`: move *Unreleased* entries under the new version and date.
- [ ] Choose the version (e.g. `1.0.0`). It is not written in any file: the
      build takes it from the git tag (hatch-vcs), and the release workflow
      checks that the packages carry it.
- [ ] Regenerate the validated dependency pins and commit them:

  ```bash
  uv pip compile pyproject.toml --extra reports --universal --python-version 3.12 -o requirements/validated-reports.txt
  uv pip compile pyproject.toml --extra napari --universal --python-version 3.12 -o requirements/validated-napari.txt
  ```

- [ ] Run `python tools/check_licenses.py` with the pinned versions installed.
- [ ] Update `docs/manual/USER_MANUAL.md` (version line, any changed steps).

## Tag and publish

- [ ] Merge to `main`; tag the merge commit `vX.Y.Z` and push the tag.
- [ ] The *Release* workflow builds and checks the packages, installs the
      wheel from the pins and runs `mtwidget selftest` on Windows, macOS, and
      Linux, and creates the GitHub release with the packages, pins, and
      self-test records.
- [ ] **PyPI:** not yet. PyPI refuses a package whose dependency is a git URL,
      and PSFWidget is pinned to a commit. When PSFWidget is published (on
      PyPI or the facility's own index), replace the pin with a version range
      and add PSFWidget's `pypi` job (trusted publishing, maintainer approval).
- [ ] The *Documentation* workflow publishes the API reference to GitHub Pages
      (first time: *Settings → Pages → Source: GitHub Actions*).

## After release

- [ ] Install the release on one analysis PC from the pins, in the same
      environment as PSFWidget:

  ```bash
  python -m pip install -r requirements/validated-napari.txt "microtubulewidget[napari] @ https://github.com/CU-IBIF/MicrotubuleWidget/releases/download/vX.Y.Z/microtubulewidget-X.Y.Z-py3-none-any.whl"
  ```

- [ ] Run `mtwidget selftest --out <qualification folder>` and sign the IQ/OQ record (QA-05).
- [ ] Back up each results database before the upgrade (`mtwidget track backup`); open it once (upgrades are in place and audited).
- [ ] Record the version in the instrument's QC log; add a tracking event (`mtwidget track event`) if a metric's computation changed.
- [ ] Roll out to the remaining PCs the same way.
