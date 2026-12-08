# Acquisition SOP: Microtubule Resolution Check on BPAE Cells

**Status:** Draft v0.1, for review by the facility · **Date:** 2026-12-07
**Applies to:** Zeiss LSM 980 (confocal and Airyscan), Nikon AX R (confocal and NSPARC), Yokogawa CSU-X1 (spinning disk and Live-SR)
**Related:** [User manual](USER_MANUAL.md) · [Measurement method](../METHOD.md)

Values in *italics* are proposals awaiting facility confirmation (PLAN §8).

---

## 1. Purpose

To acquire 3D stacks of the BPAE reference slide so that MicrotubuleWidget
can measure microtubule widths comparably across days, operators, modalities,
and instruments. The most important rules: **never saturate**, **sample at
Nyquist or finer**, **image the same field in confocal and SR mode**, and
**keep settings and processing fixed per configuration**.

## 2. Sample

- Slide: BPAE cells; DAPI, Texas Red-X phalloidin, anti-α-tubulin with
  BODIPY FL secondary (*FluoCells prepared slide #2, lot to be recorded*).
- Record slide ID and lot in the microtubule profile (`[sample]`). When a
  slide is replaced, record an event (the tool does it automatically when the
  slide ID changes).
- Store dark at 2–8 °C; let the slide reach room temperature before use;
  clean the coverslip with lens tissue and ethanol, never solvents on the
  mounting edge.
- Use a fresh area of the slide for each session (BODIPY FL bleaches). Note
  the stage coordinates of every field in the file (vendor software does this
  automatically).

## 3. Field selection

- Choose **flat, well-spread cells** with a clear microtubule network in the
  periphery: many single, separated microtubules, few crossings.
- Avoid the perinuclear region, mitotic or rounded cells, and debris.
- Field of view: *about 40 × 40 µm* covering the periphery of one or two
  cells.
- Per session: *3 fields per configuration*, each imaged in both modes of
  the pair (§6).

## 4. Common settings

| Setting | Value |
|---|---|
| Objective | *Highest-NA oil objective, same NA on all instruments if possible (e.g. 63×/1.40 or 60×/1.40); objective clean; correct immersion oil; correction collar (if any) at 0.17 mm* |
| Channel to measure | BODIPY FL: 488 nm excitation, emission ≈ 500–550 nm |
| Helper channels | DAPI (405 nm) for the nucleus mask; phalloidin (561/594 nm) optional. Acquire sequentially (frame- or line-switching) to avoid crosstalk into the tubulin channel |
| Lateral pixel size | Confocal ≤ *60 nm*; SR ≤ *35–40 nm* (Airyscan SR, NSPARC, Live-SR). Use the vendor's Nyquist button and stay at or below it |
| z step | Confocal ≤ *150 nm*; SR ≤ *120 nm* |
| z range | From *1 µm below* the lowest microtubules (glass side) to *1 µm above* the highest in the periphery; typically 2–4 µm. The microtubules must not touch the first or last plane |
| Intensity | **No saturated pixels in the tubulin channel.** Use the range indicator / LUT with saturation colour; aim for *the brightest single microtubules at 50–70% of full scale*. Bright bundles and centrosomes may approach the top but must not clip |
| Offset | Background just above zero (no clipping at zero) |
| Averaging | Line or frame averaging as needed for peak SNR ≥ 20 on single microtubules; keep the same averaging every session |
| Bit depth | Highest available (16-bit) |
| Save | Native format (CZI, ND2) with all metadata. **Keep the raw (unprocessed) SR data** next to the processed result (needed for the saturation check) |

## 5. Instrument-specific settings

### 5.1 Zeiss LSM 980: confocal and Airyscan

- Confocal: GaAsP detector, pinhole *1 AU* at 515 nm.
- Airyscan: *SR mode (or SR-4Y/8Y as standard)*, zoom for Nyquist; same
  laser line and detection range.
- Processing: Airyscan processing **3D**, strength *fixed at a value agreed
  by the facility (e.g. "standard"/auto recorded)*. Save both raw (`.czi`
  before processing) and processed files.
- Same z range and step for both modes, or the SR step if the tool should
  compare at the finer sampling.

### 5.2 Nikon AX R: confocal and NSPARC

- Confocal: standard detector, pinhole *1.0 AU*.
- NSPARC: NSPARC detector, zoom for Nyquist.
- Processing: *NSPARC reconstruction only / with NIS deconvolution (algorithm
  and iterations to be fixed)*; record in the profile; save raw ND2 as well
  as any processed ND2.

### 5.3 Yokogawa CSU-X1: spinning disk and Live-SR

- Spinning disk: 50 µm pinhole disk, camera binning 1×1; exposure for SNR
  ≥ 20 without saturation.
- Live-SR: Live-SR module on; same camera, exposure adjusted for signal;
  *processing preset fixed by the facility*; save raw and processed data.
- Record the camera pixel size and magnification in the profile if the file
  does not (TIFF exports).

## 6. Paired acquisition

1. Find the field in confocal (or spinning-disk) mode with low laser power.
2. Set up both modes (§5) before acquiring either, so the field is exposed
   as little as possible.
3. Acquire **confocal first in odd sessions and SR first in even sessions**
   (alternation balances bleaching; the tool also checks for bleaching).
4. Do not move the stage or focus between the two acquisitions.
5. Name the files by the facility convention; the tool pairs them by stage
   position and time (or put both in one file as two series, if the software
   allows).

## 7. Before leaving the microscope

- Check that each file opens and shows no saturation (histogram).
- Check that raw and processed SR files are both saved.
- Copy files to the watch folder of the instrument (if automation is used)
  or analyse them in napari (user manual §3).

## 8. Records

Record in the session (the tool asks for missing values): operator, slide ID,
any deviation from this SOP and why. Deviations that change resolution
(different objective, pinhole, processing) must use a different profile
configuration, not the tracked one.
