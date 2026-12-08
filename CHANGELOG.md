# Changelog

## Unreleased

### M2 (segmentation and widths, synthetic data)

- Filament segmentation: ridge filter on the focus projection, robust
  threshold, skeleton graph with junction zones and segment centrelines
  refined through the measured centres (SEG-01, SEG-02).
- Cross-sections every 100 nm from pixel centres, Gaussian fits laterally
  and axially, segment and field summaries (MET-01 … MET-07).
- Selection with recorded reasons: saturation, length, curvature, focus at
  the stack edge, tilt, crowding and junctions per station, fit quality,
  SNR/SBR, bundles, width outliers; NOT EVALUATED fields (SEG-03 … SEG-14).
- `mtwidget analyze`: command line analysis of a file, writing CSV tables
  and a JSON run record (AUT-01, REP-04).
- `tools/width_accuracy.py` and `docs/validation/width_accuracy.md`:
  NFR-01 and NFR-02 met on synthetic fields.
- METHOD and PLAN amended for the 2D focus projection, reason order and
  per-station crowding.

### M0 (foundation)

- Project scaffold mirroring PSFWidget: versions from git, ruff, mypy,
  pre-commit, CI on three OSes, requirement markers, traceability tool with
  user needs, licence check.
- PSFWidget pinned as a dependency, with a run-time compatibility check
  (`microtubulewidget.compat`, NFR-13) and an inventory of the API used.
- Labelled-microtubule model (`microtubulewidget.theory`, MET-08).
- Synthetic microtubule fields with ground truth (`microtubulewidget.synthetic`,
  T0.4), including bundles, tilted and saturated filaments, and pairs.
- Status document, licence audit, data request for reference images.

### Plan

- Project plan, V&V plan, measurement method, traceability matrix, draft user
  manual, draft acquisition SOP, and draft example profiles for review (M0).
