"""GLP commands: report approval and verification, and the self-test (QA-02, QA-05).

``mtwidget approve`` records a reviewer's electronic signature on a report
file: who, when, on which computer, approved or rejected, the meaning of the
signature, and a comment. It is stored append-only in the results database,
tied to the report's SHA-256, and written to ``<report>.signature.json``
beside the report, so ``mtwidget verify`` can tell whether the report has
changed since it was signed. Reports are never regenerated in place; a
re-issued report is a new file, and its approval the next revision.

``mtwidget selftest`` runs known-answer checks on synthetic microtubules
(width, selection, pairing, database, reports), records the environment with
the PSFWidget version, and writes an IQ/OQ record for sign-off.

As PSFWidget's ``approve``, ``verify``, and ``selftest``, with the same exit
codes.
"""

from __future__ import annotations

import argparse
import json
import platform
import socket
import sqlite3
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any

from microtubulewidget import __version__
from microtubulewidget.tracking.store import ResultsStore, user_name

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_NOT_APPROVED = 7
"""``verify``: no approval matches the report's current content."""

DEFAULT_MEANING = "reviewed; results and report are complete and correct"
KEY_PACKAGES = (
    "psfwidget",
    "numpy",
    "scipy",
    "scikit-image",
    "tifffile",
    "czifile",
    "nd2",
    "liffile",
    "matplotlib",
    "reportlab",
    "openpyxl",
    "napari",
    "PySide6",
)


# ---------------------------------------------------------------- approval (QA-02)


def signature_path(report: Path) -> Path:
    """Return the path of a report's signature file."""
    return report.with_name(report.name + ".signature.json")


def approve(
    database: str | Path,
    report: str | Path,
    *,
    approved: bool,
    meaning: str,
    comment: str = "",
    user: str | None = None,
    target: str | None = None,
    target_id: int | None = None,
) -> tuple[dict[str, Any], Path]:
    """Record an approval and write the signature file; return the record and the file."""
    from psfwidget.report.paths import unique

    path = Path(report)
    with ResultsStore(database, create=False) as store:
        record = store.approve(
            path,
            approved=approved,
            meaning=meaning,
            comment=comment,
            user=user,
            target=target,
            target_id=target_id,
        )
    target_file = unique(signature_path(path))
    content = {"report": path.name, "database": str(Path(database).resolve()), **record}
    target_file.write_text(json.dumps(content, indent=2), encoding="utf-8")
    return record, target_file


def _run_approve(args: argparse.Namespace) -> int:
    target, target_id = (
        ("pair", args.pair)
        if args.pair is not None
        else ("session", args.session)
        if args.session is not None
        else (None, None)
    )
    record, written = approve(
        args.db,
        args.report,
        approved=not args.reject,
        meaning=args.meaning,
        comment=args.comment or "",
        user=args.user,
        target=target,
        target_id=target_id,
    )
    print(
        f"{record['decision'].capitalize()} by {record['user']} on {record['host']} at "
        f"{record['utc']} (revision {record['revision']}).\n"
        f"Report SHA-256 {record['report_sha256']}\nSignature file {written}"
    )
    return EXIT_OK


def verify(database: str | Path, report: str | Path) -> tuple[list[dict[str, Any]], bool]:
    """Return the approvals that match the report, and whether it was ever signed."""
    path = Path(report)
    with ResultsStore(database, create=False) as store:
        matches = store.approvals_for(path)
        named = any(a["report_name"] == path.name for a in store.approvals())
    return matches, named


def _run_verify(args: argparse.Namespace) -> int:
    path = Path(args.report)
    if not path.is_file():
        print(f"mtwidget: error: no report file {path}", file=sys.stderr)
        return 2
    matches, named = verify(args.db, path)
    if matches:
        for a in matches:
            print(
                f"{path.name}: {a['decision']} by {a['user']} at {a['utc']} "
                f"(revision {a['revision']}): {a['meaning']}"
            )
        return EXIT_OK
    if named:
        print(f"{path.name} has CHANGED since it was signed; no approval matches its content.")
    else:
        print(f"{path.name} has not been signed.")
    return EXIT_NOT_APPROVED


# ---------------------------------------------------------------- self-test (QA-05)


@dataclass(frozen=True)
class Check:
    """One self-test check and its outcome."""

    name: str
    requirement: str
    passed: bool
    detail: str
    seconds: float


def environment() -> dict[str, Any]:
    """Return the installation details the self-test records (IQ)."""
    versions: dict[str, str | None] = {}
    for name in KEY_PACKAGES:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    return {
        "microtubulewidget": __version__,
        "python": sys.version.split()[0],
        "implementation": platform.python_implementation(),
        "os": platform.platform(),
        "machine": platform.machine(),
        "host": socket.gethostname(),
        "user": user_name(None),
        "executable": sys.executable,
        "packages": versions,
    }


def _check_compatibility(_: Path) -> str:
    from microtubulewidget.compat import require_compatible_psfwidget

    require_compatible_psfwidget()
    return f"PSFWidget {metadata.version('psfwidget')} is in the supported range"


def _check_theory(_: Path) -> str:
    from psfwidget.theory import scalar_width

    width = scalar_width("confocal", 488.0, 515.0, 1.4, 1.518, 1.0)
    lateral = 1000 * width.lateral_um
    if not 150 < lateral < 200:
        raise AssertionError(f"confocal 488/515 NA 1.4 lateral width {lateral:.0f} nm")
    return f"confocal 488/515 nm, NA 1.4, 1 AU: lateral PSF {lateral:.0f} nm (METHOD §3: 176)"


def _field(seed: int, **options: Any) -> Any:
    import numpy as np

    from microtubulewidget.synthetic import make_microtubule_field

    return make_microtubule_field(np.random.default_rng(seed), **options)


def _analyse(field: Any) -> Any:
    from microtubulewidget.analysis import analyze_volume
    from microtubulewidget.theory.tube import expected_width_um

    return analyze_volume(
        field.data, field.voxel_size_um, expected_width_um(*field.optics.fwhm_um[:2])
    )


def _check_width(_: Path) -> str:
    field = _field(11, n_single=10, shape=(24, 256, 256))
    result = _analyse(field)
    if result.lateral is None or result.axial is None:
        raise AssertionError("no field width")
    errors = (
        result.lateral.mean / field.truth.lateral_fwhm_nm - 1,
        result.axial.mean / field.truth.axial_fwhm_nm - 1,
    )
    if max(abs(e) for e in errors) > 0.03:
        raise AssertionError(f"width errors {errors[0]:+.1%}, {errors[1]:+.1%} (limit 3%)")
    again = _analyse(field)
    if again.lateral is None or again.lateral.mean != result.lateral.mean:
        raise AssertionError("a second analysis of the same data differs")
    return (
        f"lateral {result.lateral.mean:.0f} nm (truth {field.truth.lateral_fwhm_nm:.0f}, "
        f"{errors[0]:+.1%}), axial {result.axial.mean:.0f} nm (truth "
        f"{field.truth.axial_fwhm_nm:.0f}, {errors[1]:+.1%}); bit-identical on re-analysis"
    )


def _check_selection(_: Path) -> str:
    field = _field(12, n_single=6, n_bundles=2, n_tilted=2, n_saturated=1, shape=(24, 256, 256))
    counts = _analyse(field).counts()
    missing = [r for r in ("bundle", "tilted", "saturated") if not counts.get(r)]
    if missing or not counts["accepted"]:
        raise AssertionError(f"counts {counts}; no {', '.join(missing) or 'accepted'} segments")
    shown = ", ".join(f"{k} {v}" for k, v in counts.items() if v)
    return f"defects rejected with their reasons ({shown})"


def _check_pairing(_: Path) -> str:
    import numpy as np

    from microtubulewidget.compare.pair import PAIRED, compare_fields
    from microtubulewidget.compare.pairing import PairMember
    from microtubulewidget.synthetic import OpticsSpec, make_pair

    reference, enhanced = make_pair(
        np.random.default_rng(13),
        reference_optics=OpticsSpec((0.45, 0.18, 0.18)),
        enhanced_optics=OpticsSpec((0.40, 0.125, 0.125)),
        shift_um=(0.1, 0.27, -0.33),
        n_single=12,
        shape=(24, 256, 256),
    )
    members = [
        PairMember(name, modality, enhancement, processing, 1.0, None, None)
        for name, modality, enhancement, processing in (
            ("reference", "confocal", None, "raw"),
            ("enhanced", "confocal", "Airyscan", "sr"),
        )
    ]
    pair = compare_fields(
        _analyse(reference),
        _analyse(enhanced),
        reference.data,
        enhanced.data,
        *members,
        paired=True,
    )
    if pair.kind != PAIRED or pair.lateral is None or pair.registration is None:
        raise AssertionError(f"pair not evaluated: {pair.status} {pair.notes}")
    truth = reference.truth.lateral_fwhm_nm / enhanced.truth.lateral_fwhm_nm
    error = pair.lateral.factor / truth - 1
    shift = max(
        abs(a - b) for a, b in zip(pair.registration.shift_um, (0.1, 0.27, -0.33), strict=True)
    )
    if abs(error) > 0.03 or shift > 0.025:
        raise AssertionError(f"improvement {error:+.1%} off, shift {1000 * shift:.0f} nm off")
    return (
        f"improvement {pair.lateral.factor:.3f} (truth {truth:.3f}, {error:+.1%}) on "
        f"{pair.lateral.n} matched segments; shift within {1000 * shift:.0f} nm"
    )


def _check_records(folder: Path) -> str:
    import tifffile

    from microtubulewidget.cli import main

    field = _field(14, n_single=10, shape=(24, 256, 256))
    vz, vy, vx = field.voxel_size_um
    image = folder / "selftest_field.tif"
    tifffile.imwrite(
        image,
        field.data,
        imagej=True,
        resolution=(1 / vx, 1 / vy),
        metadata={"spacing": vz, "unit": "um", "axes": "ZYX"},
    )
    database = folder / "selftest.sqlite"
    settings = {
        "instrument_id": "selftest",
        "numerical_aperture": "1.4",
        "immersion_ri": "1.518",
        "modality": "confocal",
        "acquired_utc": "2026-01-01T09:00:00+00:00",
        "channel.0.excitation_nm": "488",
        "channel.0.emission_nm": "515",
        "channel.0.pinhole_airy": "1",
    }
    args = [
        "analyze",
        str(image),
        *[part for key, value in settings.items() for part in ("--set", f"{key}={value}")],
        "--db",
        str(database),
        "--out",
        str(folder / "out"),
        "--report",
        "html,pdf",
        "--xlsx",
        "--user",
        "selftest",
    ]
    from contextlib import redirect_stdout
    from io import StringIO

    with redirect_stdout(StringIO()):
        status = main(args)
    if status != 0:
        raise AssertionError(f"mtwidget analyze exited with {status}")
    reports = sorted((folder / "out").glob("*_report.*"))
    suffixes = sorted(p.suffix for p in reports)
    if suffixes != [".html", ".pdf", ".xlsx"] or not reports[1].read_bytes().startswith(b"%PDF"):
        raise AssertionError(f"reports written: {[p.name for p in reports]}")
    connection = sqlite3.connect(database)
    try:
        (sessions,) = connection.execute("SELECT COUNT(*) FROM sessions").fetchone()
        try:
            connection.execute("UPDATE sessions SET status = 'changed'")
        except sqlite3.DatabaseError:
            pass
        else:
            raise AssertionError("a session could be changed")
    finally:
        connection.close()
    record, _ = approve(database, reports[0], approved=True, meaning="self-test", user="selftest")
    matches, _ = verify(database, reports[0])
    if sessions != 1 or not matches or record["revision"] != 1:
        raise AssertionError("record, approval, or verification failed")
    sizes = ", ".join(f"{p.suffix[1:]} {p.stat().st_size // 1024} KB" for p in reports)
    return f"read, analysed, recorded (append-only), reported ({sizes}), signed, verified"


CHECKS: tuple[tuple[str, str, Callable[[Path], str]], ...] = (
    ("PSFWidget version", "NFR-13", _check_compatibility),
    ("theoretical PSF width", "THE-01", _check_theory),
    ("field widths within 3% and reproducible", "NFR-01, MET-05", _check_width),
    ("defective segments rejected", "NFR-02, SEG-09", _check_selection),
    ("pair registration and improvement within 3%", "CMP-02, CMP-04", _check_pairing),
    (
        "file to database, reports, and signature",
        "TRK-01, NFR-08, REP-01, REP-04, QA-02",
        _check_records,
    ),
)


def selftest(out: str | Path | None = None) -> tuple[bool, dict[str, Any], Path | None]:
    """Run the self-test; return whether it passed, the record, and the record file."""
    from psfwidget.report.paths import unique

    started = datetime.now(UTC).replace(microsecond=0)
    checks = []
    with tempfile.TemporaryDirectory(prefix="mtwidget-selftest-") as temp:
        for name, requirement, run in CHECKS:
            began = time.perf_counter()
            try:
                detail, passed = run(Path(temp)), True
            except Exception as exc:  # every check reports; none stops the others
                detail, passed = f"{type(exc).__name__}: {exc}", False
            checks.append(
                Check(name, requirement, passed, detail, round(time.perf_counter() - began, 2))
            )
    record: dict[str, Any] = {
        "record": "MicrotubuleWidget installation and operational qualification (IQ/OQ)",
        "started_utc": started.isoformat(),
        "environment": environment(),
        "checks": [asdict(c) for c in checks],
        "result": "PASS" if all(c.passed for c in checks) else "FAIL",
        "sign_off": {"performed_by": "", "reviewed_by": "", "date": "", "comments": ""},
    }
    target = None
    if out is not None:
        folder = Path(out)
        folder.mkdir(parents=True, exist_ok=True)
        stem = f"selftest_{record['environment']['host']}_{started:%Y%m%dT%H%M%SZ}"
        target = unique(folder / f"{stem}.json")
        target.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return record["result"] == "PASS", record, target


def _run_selftest(args: argparse.Namespace) -> int:
    passed, record, target = selftest(args.out)
    env = record["environment"]
    print(
        f"MicrotubuleWidget {env['microtubulewidget']} with PSFWidget "
        f"{env['packages']['psfwidget']} on {env['host']} ({env['os']}, Python {env['python']})"
    )
    for check in record["checks"]:
        mark = "PASS" if check["passed"] else "FAIL"
        print(f"  {mark}  {check['name']} [{check['requirement']}]: {check['detail']}")
    print(f"Result: {record['result']}")
    if target is not None:
        print(f"Record: {target} (fill in the sign-off section)")
    return EXIT_OK if passed else EXIT_FAILED


def add_parsers(commands: Any) -> None:
    """Add the approve, verify, and selftest commands."""
    sign = commands.add_parser(
        "approve",
        help="sign a report as approved (or rejected) in the results database",
        description=(
            "Record an electronic signature on a report file: user, time, computer, "
            "decision, meaning, and comment, tied to the file's SHA-256 (QA-02)."
        ),
    )
    sign.add_argument("report", help="the report file (HTML, PDF, or XLSX)")
    sign.add_argument("--db", required=True, metavar="FILE", help="results database")
    which = sign.add_mutually_exclusive_group()
    which.add_argument("--session", type=int, help="the session the report is for")
    which.add_argument("--pair", type=int, help="the pair the report is for")
    sign.add_argument("--reject", action="store_true", help="record a rejection instead")
    sign.add_argument(
        "--meaning",
        default=DEFAULT_MEANING,
        help=f"meaning of the signature (default: {DEFAULT_MEANING!r})",
    )
    sign.add_argument("--comment", help="optional comment")
    sign.add_argument("--user", help="your name (default: login name)")
    sign.set_defaults(run=_run_approve)

    check = commands.add_parser(
        "verify",
        help="check that a report is signed and unchanged since signing",
        description=f"Exit status {EXIT_NOT_APPROVED} if no approval matches the report.",
    )
    check.add_argument("report", help="the report file")
    check.add_argument("--db", required=True, metavar="FILE", help="results database")
    check.set_defaults(run=_run_verify)

    test = commands.add_parser(
        "selftest",
        help="run the installation self-test and write an IQ/OQ record",
        description=(
            "Check the installation on synthetic microtubules with known answers and record "
            f"the environment (QA-05). Exit status {EXIT_FAILED} if any check fails."
        ),
    )
    test.add_argument("--out", metavar="DIR", help="folder for the JSON record")
    test.set_defaults(run=_run_selftest)


__all__ = [
    "DEFAULT_MEANING",
    "EXIT_NOT_APPROVED",
    "add_parsers",
    "approve",
    "environment",
    "selftest",
    "signature_path",
    "verify",
]
