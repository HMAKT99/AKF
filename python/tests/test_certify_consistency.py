"""certify, audit and detections must agree with `akf check` on the facts.

Before 1.7.3, a file `akf check` called OK (tested, agent-stamped) was
rejected by certify at trust 0.26 with two *critical* detections, and audit
reported classification and integrity hash missing when both were present.
"""

import subprocess
import sys

import pytest

from akf.certify import certify_file
from akf.check import check_file
from akf.compliance import audit
from akf.detection import run_all_detections
from akf.compliance import _load_unit


def _stamp(path, evidence=None, label=None):
    cmd = [sys.executable, "-m", "akf", "stamp", str(path), "--agent", "claude-code"]
    if evidence:
        cmd += ["--evidence", evidence]
    if label:
        cmd += ["--label", label]
    subprocess.run(cmd, check=True, capture_output=True)


@pytest.fixture
def tested(tmp_path):
    f = tmp_path / "m.py"
    f.write_text("def add(a, b):\n    return a + b\n")
    _stamp(f, "12/12 tests passed")
    return f


@pytest.fixture
def reviewed(tmp_path):
    f = tmp_path / "r.md"
    f.write_text("# Notes\n")
    _stamp(f, "reviewed by @alice")
    return f


@pytest.fixture
def unverified(tmp_path):
    f = tmp_path / "u.py"
    f.write_text("y = 3\n")
    _stamp(f)
    return f


def test_audit_sees_label_hash_and_agent(tested):
    unit = _load_unit(str(tested))
    assert unit.classification == "internal"
    assert unit.integrity_hash
    assert unit.agent == "claude-code"
    checks = {c["check"]: c["passed"] for c in audit(str(tested)).checks}
    assert checks["classification_set"] and checks["integrity_hash"]


def test_confidential_label_survives(tmp_path):
    f = tmp_path / "s.md"
    f.write_text("# Secret\n")
    _stamp(f, "3/3 tests passed", label="confidential")
    assert _load_unit(str(f)).classification == "confidential"


@pytest.mark.parametrize("fixture", ["tested", "reviewed", "unverified"])
def test_certify_trust_equals_check_trust(fixture, request):
    path = request.getfixturevalue(fixture)
    assert certify_file(str(path)).trust_score == pytest.approx(check_file(str(path)).trust, abs=1e-3)


def test_tested_file_has_no_critical_detections(tested):
    report = run_all_detections(_load_unit(str(tested)))
    assert report.critical_count == 0
    triggered = {d.detection_class for d in report.results if d.triggered}
    assert "hallucination_risk" not in triggered
    assert "knowledge_laundering" not in triggered
    assert "ungrounded_ai_claims" not in triggered


def test_human_review_evidence_counts_as_review(reviewed):
    report = run_all_detections(_load_unit(str(reviewed)))
    triggered = {d.detection_class for d in report.results if d.triggered}
    assert "ai_content_without_review" not in triggered


def test_outcomes_are_coherent(tested, reviewed, unverified):
    # check threshold 0.6; certify is the stricter CI gate at 0.7
    assert check_file(str(tested)).status == "OK"
    assert not certify_file(str(tested)).certified          # 0.65 < 0.7
    assert certify_file(str(tested), min_trust=0.6).certified
    assert check_file(str(reviewed)).status == "OK"
    assert certify_file(str(reviewed)).certified
    assert check_file(str(unverified)).status == "LOW"
    res = certify_file(str(unverified))
    assert not res.certified
    assert any(d.detection_class == "hallucination_risk" for d in res.detections)


def test_compliance_issues_are_named(tested):
    issues = certify_file(str(tested)).compliance_issues
    assert issues and "unknown" not in issues
