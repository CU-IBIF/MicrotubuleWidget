# PSFWidget API used by MicrotubuleWidget (T0.2, NFR-13)

**PSFWidget pin:** commit `9c0f285e` of `main` (version `0.0.1.dev75`),
supported range `>=0.0.1.dev75,<0.2` (`microtubulewidget.compat`).

Decision D-01: MicrotubuleWidget uses only PSFWidget's public API, which
PSFWidget defines as the modules listed in its `tools/build_api_docs.py`
(`PUBLIC_MODULES`, the modules of its API reference) and, in them, every
name without a leading underscore. `tests/test_compat.py` checks that every
module and name listed under *Used now* is still there.

## Used now (M1–M5)

| Module | Names | Used for |
|---|---|---|
| `psfwidget.theory` | `scalar_width`, `Theory` | `synthetic.optics_from_theory`: synthetic fields at the resolution of a real configuration; the theory record passed to the prediction |
| `psfwidget.theory.model` | `channel_theory`, `TheoryUnavailableError` | `mtwidget analyze`: the expected filament width, which sets the filter scales and window sizes, and the channel's theory for THE-01 |
| `psfwidget.theory.psf3d` | `theoretical_psf` | `theory.predict.predict_width`: the 3-D model PSF, summed along the filament to the LSF (THE-01). Needs equal y and x steps |
| `psfwidget.tracking.store` | `ResultsDatabase`, `configurations_matching`, `ResultsDatabase.points` | `beadlink`: bead sessions of a configuration and their FWHMs (THE-03), read from a snapshot (below) |
| `psfwidget.tracking.schema` | `SchemaError` | An unreadable database is reported as such |
| `psfwidget.tracking.store` | `Configuration`, `SessionPoint`, `Event`, `EventKind`, `channel_key` | `tracking`: MicrotubuleWidget's own results are converted to PSFWidget's types so its control engine runs on them (TRK-02, TRK-03); the channel key of a configuration |
| `psfwidget.tracking.control` | `control_series`, `ControlSeries`, `SpecLine`, `BaselineMethod` | `tracking.control`: baselines, rebaselining events, Westgard evaluation and trend of every tracked metric (TRK-03); spec lines from the microtubule profile |
| `psfwidget.tracking.settings` | `TrackingSettings` | `[tracking]` of the microtubule profile (baseline sessions, metrics, rules) |
| `psfwidget.tracking.westgard` | `parse_rules`, `ALL_RULES` | Checking `[tracking] rules` |
| `psfwidget.tracking.chart` | `draw`, `ChartError` | `mtwidget track chart`: Levey-Jennings charts (needs the `charts` extra, matplotlib) |
| `psfwidget.report.document` | `Report`, `Heading`, `Paragraph`, `KeyValues`, `Table`, `Figure`, `StatusLine`, `PageBreak`, `Status`, `Branding`, `worst` | `report`: every report is built from PSFWidget's blocks, so styling and branding are PSFWidget's (REP-07) |
| `psfwidget.report.render_html`, `.publish`, `.paths` | `render_html`, `write_report`, `REPORT_FORMATS`, `check_template`, `token_values`, `render`, `unique`, `TemplateError` | HTML and PDF rendering, file-name templates, no overwriting (REP-04, REP-05) |
| `psfwidget.tracking.chart` | `metric_label`, `SURFACE`, `INK`, `INK_MUTED`, `GRID`, `SERIES`, `WARNING`, `CRITICAL` | Chart captions; the colours of the report figures |
| `psfwidget.automation.backup` | `is_network_path` | The results database refuses a network share (NFR-12) |
| `psfwidget.automation.backup` | `lower_priority` | Scheduled runs at a lower process priority (AUT-02) |
| `psfwidget.automation.schedule` | `parse_schedule`, `Schedule`, `ScheduleError` | Schedules of the automation configuration, in PSFWidget's words (AUT-02) |
| `psfwidget.analysis` | `saturation_level`, `inferred_saturation` | Detector saturation level of the stack and of a linked raw image (SEG-07, IMP-07), read the same way as for beads |
| `psfwidget.io` | `read_stack`, `list_series`, `parse_assignments`, `ImageStack.with_metadata`, `AcquisitionMetadata`, `ChannelMetadata`, `Sourced`, `Modality`, `InvalidMetadataError`, `UnsupportedFileError` | Reading files and series (IMP-01, IMP-02), `--set` overrides, metadata with sources (IMP-04, IMP-06), role emission and mountant RI from the microtubule profile, exit codes |
| `psfwidget.io` | `ImageStack.provenance` (`path`, `series_index`), `ChannelMetadata.exposure_ms`, `.dwell_us`, `.accumulation`, `.detector_gain`, `.laser_power` | Exposure and laser power (IMP-12). `microtubulewidget.light` opens the file again with the format libraries for what PSFWidget does not read (upstream request 4) |
| `psfwidget.profiles` | `load_profile`, `InstrumentProfile`, `ChannelPreset.matches`, `ProfileError` | The instrument profile a microtubule profile refers to (IMP-09); channel roles by preset (IMP-03) |
| `psfwidget.napari.session` | `AnalysisSession.metadata_rows`, `MetadataRow` | The GUI's metadata table: PSFWidget's rows (values, origins, required), less the bead values, with only the tubulin channel's optics required (UI-01). The module is Qt-free |
| `psfwidget.tracking.chart` | `render` | The tracking widget's interactive chart: points and their positions for hover and click (UI-03) |

**Not public, used softly:** `psfwidget.napari._compat.guard_layer_list`,
PSFWidget's work-around for napari's layer list (DEF-01), is called when it is
there and skipped when it is not (`napari._common.guard_layers`), so a
PSFWidget without it cannot break MicrotubuleWidget.

`ImageStack.problems()` is used, but only its reasons that concern the
measured channel are kept (`acquisition.analysis_problems`): PSFWidget asks
for the optics of every channel, as every channel holds beads. This relies on
the wording "for channel N" of its messages; `tests/test_acquisition.py`
checks the filter and `tests/test_cli.py` the result on a real stack.

`ResultsDatabase` opens read-write and may migrate the schema. THE-03 needs
the user's database untouched, so `beadlink.snapshot` opens it with SQLite
`mode=ro` and copies it with the backup API into a temporary folder, and
`ResultsDatabase` opens the copy. When PSFWidget gains a read-only mode
(upstream request 1), the snapshot can go.

## Planned use

| Milestone | Module | Names | Public? |
|---|---|---|---|
| M5 GUI | `psfwidget.napari` series dialog | Not used: Qt widgets are not in PSFWidget's API, so MicrotubuleWidget has a small dialog of its own (`napari._common.choose_series`); upstream request 2 stands | **No** |
| M2 synthetic | `psfwidget.synthetic` | — | Yes, but its camera is coupled to bead rendering; MicrotubuleWidget keeps an equivalent `CameraSpec` |
| M4 tracking | `psfwidget.tracking.merge` | Not used: its merge is tied to PSFWidget's schema, so `ResultsStore.merge` is MicrotubuleWidget's own (by UUID, idempotent) | Yes |
| M4 reports | `psfwidget.report.document`, `.publish`, `.paths`, `.status` | Report model, HTML/PDF rendering, path templates, status | Yes |
| M4 automation | `psfwidget.automation.runner`, `.config`, `.glp` | Not used: PSFWidget's runner calls its own bead analysis, and its configuration has no pairing, so MicrotubuleWidget has its own runner and configuration on PSFWidget's schedules (above) | Yes |

## Upstream requests (to raise on PSFWidget)

1. A read-only mode for `ResultsDatabase` (`sqlite` `mode=ro`, no schema
   migration, no file creation), for THE-03.
2. A reusable series-selection dialog outside the Qt-only module, or making
   it part of the public API, for IMP-02 in the GUI.
3. A way to name the generating program in reports: `render_html` and
   `render_pdf` write "Generated … by PSFWidget" in the footer and set the PDF
   author to PSFWidget. MicrotubuleWidget prefixes its name and version to the
   footer meanwhile (REP-06).
4. Laser power, and exposures that differ between channels, read from the
   files (PSFWidget's open items D3 and D4). `microtubulewidget.light` reads
   them meanwhile, into the same `ChannelMetadata` fields; when PSFWidget does,
   that module can go (IMP-12).
