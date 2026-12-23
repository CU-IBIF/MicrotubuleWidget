"""Tests for exposure and laser power from the image file (IMP-12).

The text and XML snippets reproduce the structure of vendor files, as in
PSFWidget's reader tests; the facility's files are not available in CI.
"""

from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from xml.etree import ElementTree

import numpy as np
import openpyxl
import pytest
import tifffile
from psfwidget.io import AcquisitionMetadata, ChannelMetadata, Sourced

from microtubulewidget.acquisition import LIGHT_SETTINGS, light_settings, light_values
from microtubulewidget.cli import EXIT_OK, main
from microtubulewidget.light import (
    ChannelLight,
    fill_channel,
    light_from_czi,
    light_from_lif,
    light_from_nikon_text,
    light_from_ome,
    with_light,
)
from microtubulewidget.synthetic import make_microtubule_field
from microtubulewidget.tracking import schema
from microtubulewidget.tracking.store import ResultsStore

SPINNING_DISK = """Metadata:
Plane #1:
 Name: TRITC
 Camera Settings:   Exposure: 50 ms
  NIDAQ, MultiLaser(AOTF):
     Line:3; ExW:550; Power: 40.0; On

Plane #2:
 Name: GFP
 Camera Settings:   Exposure: 0.1 s
  NIDAQ, MultiLaser(AOTF):
     Line:1; ExW:405; Power: 10.0; Off
     Line:2; ExW:488; Power: 34.0; On
"""


def _channel(excitation: float | None = 488.0, **values: Any) -> ChannelMetadata:
    return ChannelMetadata(
        0, excitation_nm=None if excitation is None else Sourced(excitation), **values
    )


@pytest.mark.req("IMP-12")
def test_nikon_text_gives_power_and_exposure_per_channel() -> None:
    light = light_from_nikon_text(SPINNING_DISK.replace("\n", "\r\n"))
    green = fill_channel(_channel(), light["GFP"])
    assert green.laser_power is not None
    assert green.laser_power.value == 34.0
    assert green.laser_power.source == "file"
    assert "488 nm line" in green.laser_power.note
    assert green.exposure_ms is not None
    assert green.exposure_ms.value == pytest.approx(100.0)
    assert light["TRITC"].exposure_ms == 50.0
    assert light_from_nikon_text("") == {}


@pytest.mark.req("IMP-12")
def test_nikon_text_is_not_guessed() -> None:
    two_planes = "Plane #1:\n Name: a\n Line:1; ExW:488; Power: 1; On\n"
    differing = two_planes + two_planes.replace("#1", "#2").replace("Power: 1", "Power: 2")
    assert light_from_nikon_text(differing)["a"] == ChannelLight()
    # A second line that is on, without a power, makes the first one uncertain.
    unknown = light_from_nikon_text(two_planes + " Line:2; ExW:561; On\n")["a"]
    assert len(unknown.lines) == 2
    assert fill_channel(_channel(None), unknown).laser_power is None
    exposures = two_planes + " Exposure: 50 ms\n Exposure: 60 ms\n"
    assert light_from_nikon_text(exposures)["a"].exposure_ms is None


@pytest.mark.req("IMP-12")
def test_power_is_of_the_line_that_excites_the_channel() -> None:
    light = ChannelLight(((488.0, 2.0), (639.0, 5.0)))
    for excitation, expected in ((488.0, 2.0), (639.0, 5.0), (561.0, None), (None, None)):
        power = fill_channel(_channel(excitation), light).laser_power
        assert (None if power is None else power.value) == expected
    twice = ChannelLight(((488.0, 2.0), (488.0, 3.0)))
    assert fill_channel(_channel(), twice).laser_power is None
    # The profile's and the user's values are kept.
    given = _channel(laser_power=Sourced(9.0, "user"), exposure_ms=Sourced(7.0, "profile"))
    assert fill_channel(given, ChannelLight(((488.0, 2.0),), 50.0)) == given


def _czi(*channels: str) -> ElementTree.Element:
    return ElementTree.fromstring(
        "<ImageDocument><Metadata><Information><Image><Dimensions><Channels>"
        + "".join(f"<Channel>{c}</Channel>" for c in channels)
        + "</Channels></Dimensions></Image></Information></Metadata></ImageDocument>"
    )


def _czi_lasers(**intensity: str) -> str:
    return (
        "<LightSourcesSettings>"
        + "".join(
            f"<LightSourceSettings><Wavelength>{line[1:]}</Wavelength>{text}</LightSourceSettings>"
            for line, text in intensity.items()
        )
        + "</LightSourcesSettings>"
    )


@pytest.mark.req("IMP-12")
def test_czi_intensity_only_in_percent() -> None:
    percent = _czi_lasers(
        w488="<Intensity>2.50 %</Intensity>", w639="<Intensity>0.8 %</Intensity>"
    )
    volts = _czi_lasers(w488="<Intensity>2.5 V</Intensity>")
    bare = _czi_lasers(w488="<Intensity>2.5</Intensity>")
    missing = _czi_lasers(w488="")
    found = light_from_czi(_czi(percent, volts, bare, missing, ""), 5)
    powers = [fill_channel(_channel(), light).laser_power for light in found]
    assert powers[0] is not None
    assert powers[0].value == 2.5
    assert powers[1:] == [None] * 4
    assert light_from_czi(_czi(percent), 2) == []  # channels do not match the image


def _lif_setting(lasers: dict[int, float], detectors: str) -> str:
    return (
        "<ATLConfocalSettingDefinition>"
        + "".join(f'<Detector IsActive="{d}"/>' for d in detectors)
        + "".join(
            f'<LaserLineSetting LaserLine="{w}" IntensityDev="{p}"/>' for w, p in lasers.items()
        )
        + "</ATLConfocalSettingDefinition>"
    )


@pytest.mark.req("IMP-12")
def test_lif_power_per_sequential_scan() -> None:
    main_block = _lif_setting({552: 2.9}, "10")
    scans = _lif_setting({488: 14.5, 552: 0}, "10") + main_block
    image = ElementTree.fromstring(
        '<Element><Data><Image><Attachment Name="HardwareSetting">'
        f"{main_block}<LDM_Block_Sequential><LDM_Block_Sequential_List>{scans}"
        "</LDM_Block_Sequential_List></LDM_Block_Sequential></Attachment></Image></Data></Element>"
    )
    green, orange = light_from_lif(image, 2)
    assert green.lines == ((488.0, 14.5),)
    assert orange.lines == ((552.0, 2.9),)
    assert light_from_lif(image, 1)[0].lines == ((552.0, 2.9),)  # the main settings
    assert light_from_lif(image, 3) == []
    assert light_from_lif(ElementTree.fromstring("<Element/>"), 1) == []


OME = """<?xml version="1.0" encoding="UTF-8"?>
<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">
<Image ID="Image:0"><Pixels ID="Pixels:0" DimensionOrder="XYZCT" Type="uint16"
 SizeX="{x}" SizeY="{y}" SizeZ="{z}" SizeC="1" SizeT="1" PhysicalSizeX="0.05"
 PhysicalSizeY="0.05" PhysicalSizeZ="0.13">
<Channel ID="Channel:0:0" SamplesPerPixel="1" ExcitationWavelength="488">{light}</Channel>
<TiffData/>{planes}</Pixels></Image></OME>"""
LIGHT = '<LightSourceSettings ID="LightSource:0" Attenuation="0.98"/>'
PLANE = '<Plane TheZ="{z}" TheC="0" TheT="0" ExposureTime="{t}" ExposureTimeUnit="ms"/>'


@pytest.mark.req("IMP-12")
def test_ome_attenuation_and_plane_exposure() -> None:
    planes = PLANE.format(z=0, t=50) + PLANE.format(z=1, t=50)
    ((light,), named) = light_from_ome(OME.format(x=4, y=4, z=2, light=LIGHT, planes=planes), 0, 1)
    assert named == {}
    assert light.exposure_ms == 50.0
    channel = fill_channel(_channel(), light)
    assert channel.laser_power is not None
    assert channel.laser_power.value == 2.0
    differing = PLANE.format(z=0, t=50) + PLANE.format(z=1, t=60)
    text = OME.format(x=4, y=4, z=2, light="", planes=differing)
    ((light,), _) = light_from_ome(text, 0, 1)
    assert light == ChannelLight(note=light.note)
    assert light_from_ome(text, 1, 1)[0] == []
    nikon = (
        '<StructuredAnnotations><CommentAnnotation Namespace="ND2"><Value>'
        f"{SPINNING_DISK}</Value></CommentAnnotation></StructuredAnnotations></OME>"
    )
    _, named = light_from_ome(text.replace("</OME>", nikon), 0, 1)
    assert named["GFP"].lines == ((488.0, 34.0),)


class _Opened:
    """A stand-in for a vendor library's open file."""

    def __init__(self, **values: Any) -> None:
        self.__dict__.update(values)

    def __enter__(self) -> _Opened:
        return self

    def __exit__(self, *_: object) -> None:
        pass


class _Stack(SimpleNamespace):
    def with_metadata(self, metadata: AcquisitionMetadata) -> _Stack:
        return _Stack(**{**vars(self), "metadata": metadata})


@pytest.mark.req("IMP-12")
def test_each_format_is_read_from_the_file(monkeypatch: pytest.MonkeyPatch) -> None:
    def power(suffix: str, source: Any = "file") -> tuple[Any, list[str]]:
        channel = _channel(name=Sourced("GFP", source))
        stack: Any = _Stack(
            provenance=SimpleNamespace(path=Path(f"cells{suffix}"), series_index=0),
            n_channels=1,
            metadata=AcquisitionMetadata(channels=(channel,)),
        )
        filled, warnings = with_light(stack)
        found = filled.metadata.channels[0].laser_power
        return None if found is None else found.value, warnings

    text = {"description": SPINNING_DISK}
    monkeypatch.setattr("nd2.ND2File", lambda _: _Opened(text_info=text))
    assert power(".nd2") == (34.0, [])
    assert power(".nd2", "user") == (None, [])  # the name is not the file's
    root = _czi(_czi_lasers(w488="<Intensity>2.5 %</Intensity>"))
    monkeypatch.setattr("czifile.CziFile", lambda _: _Opened(xml_element=root))
    assert power(".czi") == (2.5, [])
    monkeypatch.setattr("czifile.CziFile", lambda _: _Opened(xml_element=None))
    assert power(".czi") == (None, [])
    image = ElementTree.fromstring(
        '<Element><Data><Image><Attachment Name="HardwareSetting">'
        f"{_lif_setting({488: 14.5}, '1')}</Attachment></Image></Data></Element>"
    )
    images = [SimpleNamespace(xml_element=image)]
    monkeypatch.setattr("liffile.LifFile", lambda _: _Opened(images=images))
    assert power(".lif") == (14.5, [])
    value, warnings = power(".tif")  # there is no such file
    assert value is None
    assert "could not be read" in warnings[0]


OPTICS = [
    "--set",
    "numerical_aperture=1.4",
    "--set",
    "immersion_ri=1.518",
    "--set",
    "modality=confocal",
    "--set",
    "channel.0.emission_nm=515",
    "--set",
    "channel.0.pinhole_airy=1",
    "--set",
    "instrument_id=scope",
]


@pytest.fixture(scope="module")
def images(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The same field with and without light settings in its metadata."""
    data = make_microtubule_field(np.random.default_rng(3), n_single=10).data.astype(np.uint16)
    z, y, x = data.shape
    folder = tmp_path_factory.mktemp("light")
    planes = "".join(PLANE.format(z=i, t=50) for i in range(z))
    paths = {}
    for name, light, plane in (("with", LIGHT, planes), ("without", "", "")):
        paths[name] = folder / f"{name}.ome.tif"
        xml = OME.format(x=x, y=y, z=z, light=light, planes=plane)
        tifffile.imwrite(paths[name], data, description=xml, metadata=None)
    return paths


@pytest.mark.req("IMP-12", "TRK-01", "TRK-06", "REP-01", "REP-04")
def test_recorded_reported_and_exported(
    images: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "mt.sqlite"
    assert main(["info", str(images["with"]), *OPTICS, "--no-hash"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "exposure (ms): 50.0 (file" in out
    assert "laser power: 2.0 (file" in out
    expected = {
        "with": {"exposure_ms": "50.0", "laser_power": "2.0"},
        "without": {"exposure_ms": "", "laser_power": ""},
    }
    for name, path in images.items():
        command = ["analyze", str(path), *OPTICS, "--db", str(db), "--out", str(tmp_path)]
        assert main([*command, "--report", "html", "--xlsx"]) == EXIT_OK
        stem = f"{name}.ome_s0_c0"
        with (tmp_path / f"{stem}_field.csv").open(encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                assert {k: row[k] for k in expected[name]} == expected[name]
        run = json.loads((tmp_path / f"{stem}_run.json").read_text("utf-8"))
        assert light_values(run["inputs"]) == (
            (50.0, None, None, None, 2.0) if name == "with" else (None,) * 5
        )
        (page,) = tmp_path.glob(f"{name}*report.html")
        html = page.read_text("utf-8")
        assert "Exposure and laser power" in html
        assert ("50.0 ms" in html) == (name == "with")
        assert ("not recorded</td>" in html) == (name == "without")
        (book,) = tmp_path.glob(f"{name}*report.xlsx")
        header, first = list(openpyxl.load_workbook(book)["Field"].values)[:2]
        assert dict(zip(header, first, strict=True))["laser_power"] == (
            2.0 if name == "with" else None
        )
    exported = tmp_path / "all.csv"
    assert main(["track", "export", "--db", str(db), "--out", str(exported)]) == EXIT_OK
    with exported.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    for name, values in expected.items():
        found = [r for r in rows if r["file_name"] == f"{name}.ome.tif"]
        assert found
        assert all(r[k] == v for r in found for k, v in values.items())
    # Kept in the inputs the database already stores: version 1 is unchanged (TRK-01).
    assert schema.SCHEMA_VERSION == 1
    with ResultsStore(db) as store:
        stored = light_settings(json.loads(store.session(1)["inputs_json"]))
    assert stored["laser_power"] is not None
    assert stored["laser_power"]["source"] == "file"


@pytest.mark.req("IMP-12", "TRK-06", "REP-02")
def test_pair_and_values_of_the_user(images: dict[str, Path], tmp_path: Path) -> None:
    db = tmp_path / "mt.sqlite"
    command = ["pair", str(images["with"]), str(images["without"]), *OPTICS, "--db", str(db)]
    command += ["--enhanced-set", "channel.0.laser_power=7", "--out", str(tmp_path)]
    assert main([*command, "--report", "html"]) == EXIT_OK
    (page,) = tmp_path.glob("*pair_report.html")
    html = page.read_text("utf-8")
    assert "Exposure and laser power" in html
    assert "user" in html
    with ResultsStore(db) as store:
        store.export_csv(tmp_path / "all.csv")
    with (tmp_path / "all.csv").open(encoding="utf-8") as handle:
        pair = next(r for r in csv.DictReader(handle) if r["kind"] == "pair")
    assert pair["laser_power"] == "2.0 | 7.0"
    assert pair["exposure_ms"] == "50.0 | "
    assert pair["detector_gain"] == ""


@pytest.mark.req("IMP-12", "TRK-01")
def test_sessions_recorded_before_stay_blank(images: dict[str, Path], tmp_path: Path) -> None:
    """A database written before the settings were stored opens, reads, and grows as it is."""
    db = tmp_path / "old.sqlite"
    command = ["analyze", str(images["with"]), *OPTICS, "--db", str(db), "--out", str(tmp_path)]
    assert main(command) == EXIT_OK
    raw = sqlite3.connect(db)
    (text,) = raw.execute("SELECT inputs_json FROM sessions").fetchone()
    inputs = json.loads(text)
    for channel in inputs["metadata"]["channels"]:
        for key in LIGHT_SETTINGS:
            del channel[key]
    # The append-only trigger is lifted only to rebuild a session of the earlier program.
    (trigger,) = raw.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'sessions_no_update'"
    ).fetchone()
    with raw:
        raw.execute("DROP TRIGGER sessions_no_update")
        raw.execute("UPDATE sessions SET inputs_json = ?", (json.dumps(inputs),))
        raw.execute(trigger)
    raw.close()
    assert main([*command, "--record-again", "--overwrite"]) == EXIT_OK
    with ResultsStore(db) as store:
        old, new = (json.loads(store.session(i)["inputs_json"]) for i in (1, 2))
        assert light_values(old) == (None,) * 5
        assert light_values(new) == (50.0, None, None, None, 2.0)
        store.export_csv(tmp_path / "all.csv")
    with (tmp_path / "all.csv").open(encoding="utf-8") as handle:
        powers = {r["id"]: r["laser_power"] for r in csv.DictReader(handle)}
    assert powers == {"1": "", "2": "2.0"}
