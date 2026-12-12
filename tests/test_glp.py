"""Tests for approval, verification, and the self-test (QA-01, QA-02, QA-05)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from microtubulewidget import glp
from microtubulewidget.cli import EXIT_ERROR, EXIT_OK, main
from microtubulewidget.tracking.store import ResultsStore, TrackingError
from test_tracking import _pair, field


@pytest.mark.req("QA-01", "QA-02", "AUT-01")
def test_approve_and_verify(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = tmp_path / "mt.sqlite"
    with ResultsStore(db) as store:
        store.record_field(field(0, 200))
        _pair(store, 1, 1.4)
    report = tmp_path / "report.html"
    report.write_text("<html>results</html>", encoding="utf-8")
    common = ["--db", str(db), "--user", "Dr. Reviewer"]
    assert main(["verify", str(report), "--db", str(db)]) == glp.EXIT_NOT_APPROVED
    assert "has not been signed" in capsys.readouterr().out
    assert main(["approve", str(report), *common, "--session", "1", "--comment", "ok"]) == 0
    out = capsys.readouterr().out
    assert "Approved by Dr. Reviewer" in out
    assert "(revision 1)" in out
    signature = glp.signature_path(report)
    content = json.loads(signature.read_text(encoding="utf-8"))
    assert content["target"] == "session"
    assert content["target_id"] == 1
    assert len(content["report_sha256"]) == 64
    assert main(["verify", str(report), "--db", str(db)]) == EXIT_OK
    assert "approved by Dr. Reviewer" in capsys.readouterr().out
    # A second review is the next revision; its signature file does not replace the first.
    assert main(["approve", str(report), *common, "--session", "1", "--reject"]) == EXIT_OK
    assert "Rejected" in capsys.readouterr().out
    assert (tmp_path / "report.html.signature_2.json").exists()
    with ResultsStore(db) as store:
        revisions = [(a["decision"], a["revision"]) for a in store.approvals()]
        audit = [e["action"] for e in store.audit_log()]
    assert revisions == [("approved", 1), ("rejected", 2)]
    assert audit[-2:] == ["report approved", "report rejected"]
    # A changed report no longer verifies.
    report.write_text("<html>changed</html>", encoding="utf-8")
    assert main(["verify", str(report), "--db", str(db)]) == glp.EXIT_NOT_APPROVED
    assert "CHANGED" in capsys.readouterr().out
    assert main(["verify", str(tmp_path / "none.html"), "--db", str(db)]) == EXIT_ERROR
    # Pairs; errors.
    assert main(["approve", str(report), *common, "--pair", "1"]) == EXIT_OK
    assert main(["approve", str(report), *common, "--pair", "9"]) == EXIT_ERROR
    assert main(["approve", str(report), *common, "--meaning", " "]) == EXIT_ERROR
    assert main(["approve", str(tmp_path / "no.pdf"), *common]) == EXIT_ERROR
    assert main(["approve", str(report), "--db", str(tmp_path / "no.sqlite")]) == EXIT_ERROR
    with ResultsStore(db) as store, pytest.raises(TrackingError, match="both"):
        store.approve(report, approved=True, meaning="x", target="session")
    with ResultsStore(db) as store, pytest.raises(TrackingError, match="cannot approve"):
        store.approve(report, approved=True, meaning="x", target="slide", target_id=1)


@pytest.mark.req("QA-05", "AUT-01")
def test_selftest(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["selftest", "--out", str(tmp_path)]) == EXIT_OK
    out = capsys.readouterr().out
    assert "Result: PASS" in out
    assert out.count("  PASS  ") == len(glp.CHECKS)
    (written,) = tmp_path.glob("selftest_*.json")
    record = json.loads(written.read_text(encoding="utf-8"))
    assert record["result"] == "PASS"
    assert record["environment"]["packages"]["psfwidget"]
    assert set(record["sign_off"]) == {"performed_by", "reviewed_by", "date", "comments"}


def test_selftest_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_: Path) -> str:
        raise AssertionError("wrong answer")

    monkeypatch.setattr(glp, "CHECKS", (("broken", "QA-05", broken), *glp.CHECKS[:2]))
    passed, record, target = glp.selftest()
    assert not passed
    assert target is None
    assert record["checks"][0]["detail"] == "AssertionError: wrong answer"
    assert [c["passed"] for c in record["checks"]] == [False, True, True]
    assert main(["selftest"]) == glp.EXIT_FAILED
