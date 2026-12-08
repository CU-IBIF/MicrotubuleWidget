# PSFWidget API used by MicrotubuleWidget (T0.2, NFR-13)

**PSFWidget pin:** commit `44e36899` of `main` (version `0.0.1.dev72`),
supported range `>=0.0.1.dev72,<0.2` (`microtubulewidget.compat`).

Decision D-01: MicrotubuleWidget uses only PSFWidget's public API, which
PSFWidget defines as the modules listed in its `tools/build_api_docs.py`
(`PUBLIC_MODULES`, the modules of its API reference) and, in them, every
name without a leading underscore. `tests/test_compat.py` checks that every
module and name listed under *Used now* is still there.

## Used now (M1, M2)

| Module | Names | Used for |
|---|---|---|
| `psfwidget.theory` | `scalar_width` | `synthetic.optics_from_theory`: synthetic fields at the resolution of a real configuration; predicted widths in M3 |
| `psfwidget.theory.model` | `channel_theory`, `TheoryUnavailableError` | `mtwidget analyze`: the expected filament width (PSF convolved with the tube), which sets the filter scales and window sizes |
| `psfwidget.analysis` | `saturation_level`, `inferred_saturation` | Detector saturation level of the stack and of a linked raw image (SEG-07, IMP-07), read the same way as for beads |
| `psfwidget.io` | `read_stack`, `list_series`, `parse_assignments`, `ImageStack.with_metadata`, `AcquisitionMetadata`, `ChannelMetadata`, `Sourced`, `Modality`, `InvalidMetadataError`, `UnsupportedFileError` | Reading files and series (IMP-01, IMP-02), `--set` overrides, metadata with sources (IMP-04, IMP-06), role emission and mountant RI from the microtubule profile, exit codes |
| `psfwidget.profiles` | `load_profile`, `InstrumentProfile`, `ChannelPreset.matches`, `ProfileError` | The instrument profile a microtubule profile refers to (IMP-09); channel roles by preset (IMP-03) |

`ImageStack.problems()` is used, but only its reasons that concern the
measured channel are kept (`acquisition.analysis_problems`): PSFWidget asks
for the optics of every channel, as every channel holds beads. This relies on
the wording "for channel N" of its messages; `tests/test_acquisition.py`
checks the filter and `tests/test_cli.py` the result on a real stack.

## Planned use

| Milestone | Module | Names | Public? |
|---|---|---|---|
| M5 GUI | `psfwidget.napari` series dialog | — | **No** (Qt widgets are not in PSFWidget's API). Upstream request, or a small dialog of our own |
| M2 synthetic | `psfwidget.synthetic` | — | Yes, but its camera is coupled to bead rendering; MicrotubuleWidget keeps an equivalent `CameraSpec` |
| M3 theory | `psfwidget.theory`, `.scalar`, `.model`, `.psf3d` | `channel_theory`, `Theory`, `nyquist_voxel_um`, `ism_width`, `theoretical_psf` | Yes |
| M3 bead link | `psfwidget.tracking.store` | `ResultsDatabase` | Yes, but it opens read-write and may migrate the schema; THE-03 needs read-only access. Upstream request |
| M4 tracking | `psfwidget.tracking.control`, `.westgard`, `.chart`, `.merge` | Baselines, Levey-Jennings series, Westgard rules, charts, import | Yes |
| M4 reports | `psfwidget.report.document`, `.publish`, `.paths`, `.status` | Report model, HTML/PDF rendering, path templates, status | Yes |
| M4 automation | `psfwidget.automation.config`, `.schedule`, `.runner`, `.backup`, `.glp` | Schedules, runs, backups, GLP helpers | Yes; whether the runner can drive another package's analysis is checked when M4 starts |

## Upstream requests (to raise on PSFWidget)

1. A read-only mode for `ResultsDatabase` (`sqlite` `mode=ro`, no schema
   migration, no file creation), for THE-03.
2. A reusable series-selection dialog outside the Qt-only module, or making
   it part of the public API, for IMP-02 in the GUI.
