# Real test images (T0.3; VV_PLAN §3 GOLD-MT)

Real images are **never committed**: they can carry personal data in their
metadata (user names, computer names), and they are large. Small crops for
the integration tests will be listed in `manifest.json` with their SHA-256
and kept in external storage, as PSFWidget does (`tools/fetch_test_data.py`
will be added in M1 when the first files arrive).

## Wanted from the facility (per the [acquisition SOP](../../docs/manual/ACQUISITION_SOP.md))

| ID | Instrument | Content | Format |
|---|---|---|---|
| MT-980-P1 … P3 | Zeiss LSM 980 | 3 fields, each confocal (1 AU) and Airyscan; Airyscan raw and processed | CZI |
| MT-AXR-P1 … P3 | Nikon AX R | 3 fields, each confocal (1 AU) and NSPARC (raw and any processed) | ND2 |
| MT-CSU-P1 … P3 | Yokogawa CSU-X1 | 3 fields, each spinning disk and Live-SR (raw and processed) | ND2 or TIFF |
| MT-SAT | any | 1 field acquired deliberately saturated | native |
| MT-UNDER | any | 1 field at 2× the Nyquist pixel size | native |

For each file record: instrument, objective, mode, processing (preset and
software version), pixel size, z step, slide ID, operator, date. Before any
file is shared outside the facility, inspect its metadata for personal data.
