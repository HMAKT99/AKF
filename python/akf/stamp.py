"""AKF v1.0 — One-line stamp API for AI agents.

Usage:
    import akf
    akf.stamp("Fixed auth bypass", kind="code_change",
              evidence=["42/42 tests passed", "mypy: 0 errors"],
              agent="claude-code", model="claude-sonnet-4-20250514")

    # File-level stamping
    unit = akf.stamp_file("report.pdf",
              model="gpt-4o",
              claims=["Summary verified by legal team"],
              trust_score=0.92)
"""

import os
import re
from datetime import datetime, timezone
from typing import List, Optional, Union

from .models import AKF, Claim, Evidence, Origin


# ---------------------------------------------------------------------------
# Evidence string parser — auto-detects evidence type from plain text
# ---------------------------------------------------------------------------

_EVIDENCE_PATTERNS = [
    (r"\d+/\d+\s*tests?\s*pass", "test_pass"),
    (r"all\s*tests?\s*pass", "test_pass"),
    (r"tests?\s*pass", "test_pass"),
    (r"pytest.*pass", "test_pass"),
    (r"mypy.*0\s*error", "type_check"),
    (r"type.?check.*pass", "type_check"),
    (r"type.?check.*clean", "type_check"),
    (r"0\s*type\s*error", "type_check"),
    (r"lint.*clean", "lint_clean"),
    (r"lint.*pass", "lint_clean"),
    (r"eslint.*0", "lint_clean"),
    (r"ruff.*0", "lint_clean"),
    (r"0\s*lint\s*error", "lint_clean"),
    (r"ci\s*pass", "ci_pass"),
    (r"ci.*green", "ci_pass"),
    (r"pipeline.*pass", "ci_pass"),
    (r"build.*pass", "ci_pass"),
    (r"build.*success", "ci_pass"),
    (r"human.*review", "human_review"),
    (r"code.*review", "human_review"),
    (r"approved\s*by", "human_review"),
    (r"reviewed\s*by", "human_review"),
    (r"peer.*review", "human_review"),
]


# A review "by" an agent is not a human review. Without this, an agent writing
# "reviewed by claude-code" would grant itself the strongest evidence type.
_AGENT_REVIEWER = re.compile(
    r"(?:reviewed|approved|review(?:ed)?)\s*by\s*@?[\w.-]*"
    r"(?:claude|gpt|codex|copilot|cursor|gemini|llm|agent|bot|devin|aider|openclaw|windsurf)",
)
_AGENT_REVIEW_PHRASE = re.compile(r"\b(?:agent|ai|llm|self)[\s-]*(?:review|check)")


def _parse_metrics(s: str) -> Optional[dict]:
    """Extract receipt strength from an evidence string (#125).

    Recognizes "42/42 tests passed" (pass fraction) and
    "coverage: 85%" / "85% coverage" (coverage ratio).
    """
    metrics: dict = {}
    frac = re.search(r"(\d+)\s*/\s*(\d+)\s*tests?", s.lower())
    if frac:
        passed, total = int(frac.group(1)), int(frac.group(2))
        metrics["tests_passed"] = float(passed)
        metrics["tests_total"] = float(total)
    cov = re.search(r"coverage[:\s]+(\d{1,3})\s*%|(\d{1,3})\s*%\s+coverage", s.lower())
    if cov:
        metrics["coverage"] = int(cov.group(1) or cov.group(2)) / 100.0
    return metrics or None


def parse_evidence_string(s: str) -> Evidence:
    """Parse a plain-text evidence string into an Evidence object.

    Auto-detects type from common patterns (test_pass, type_check,
    lint_clean, ci_pass, human_review) and receipt strength metrics.
    A review attributed to an agent ("reviewed by claude-code", "agent
    review") is 'agent_review', never 'human_review'. Falls back to 'other'.
    """
    lower = s.lower()
    ev_type = "other"
    for pattern, etype in _EVIDENCE_PATTERNS:
        if re.search(pattern, lower):
            ev_type = etype
            break
    if ev_type == "human_review" and (
        _AGENT_REVIEWER.search(lower) or _AGENT_REVIEW_PHRASE.search(lower)
    ):
        ev_type = "agent_review"

    return Evidence(
        type=ev_type,
        detail=s,
        timestamp=datetime.now(timezone.utc).isoformat(),
        metrics=_parse_metrics(s),
    )


def _to_evidence_list(evidence: list) -> List[Evidence]:
    """Convert mixed evidence list (Evidence, dict, str) to Evidence objects."""
    result = []
    for item in evidence:
        if isinstance(item, Evidence):
            result.append(item)
        elif isinstance(item, dict):
            result.append(Evidence(**item))
        elif isinstance(item, str):
            result.append(parse_evidence_string(item))
        else:
            raise TypeError(f"Unsupported evidence type: {type(item)}")
    return result


# ---------------------------------------------------------------------------
# stamp() — the one-liner
# ---------------------------------------------------------------------------

def stamp(
    content: str,
    *,
    confidence: float = 0.7,
    kind: str = "claim",
    evidence: Optional[list] = None,
    agent: Optional[str] = None,
    model: Optional[str] = None,
    tools: Optional[List[str]] = None,
    session: Optional[str] = None,
    ai_generated: bool = True,
    **kwargs,
) -> AKF:
    """One-line API for AI agents to create an AKF unit.

    Args:
        content: What the agent did or claims.
        confidence: Trust score 0.0-1.0 (default 0.7).
        kind: Kind of claim (claim, code_change, decision, suggestion,
              review, test_result, diagnosis). Default "claim".
        evidence: List of evidence — strings, dicts, or Evidence objects.
        agent: Agent identifier (e.g. "claude-code").
        model: Model identifier (e.g. "claude-sonnet-4-20250514").
        tools: Tools used during the action.
        session: Session identifier for grouping stamps.
        ai_generated: Whether AI-generated (default True).
        **kwargs: Extra fields passed to Claim.

    Returns:
        AKF unit with a single claim.
    """
    # Process evidence
    evidence_objects = None
    if evidence is not None:
        evidence_objects = _to_evidence_list(evidence)

    # Build claim
    claim_kwargs = {
        "ai_generated": ai_generated,
        "kind": kind,
        "source": kwargs.pop("source", "unspecified"),
        "authority_tier": kwargs.pop("authority_tier", 5 if ai_generated else 3),
        "verified": kwargs.pop("verified", False),
    }
    claim_kwargs.update(kwargs)
    if evidence_objects:
        claim_kwargs["evidence"] = evidence_objects
    if model:
        claim_kwargs["origin"] = Origin(type="ai", model=model)

    claim = Claim(content=content, confidence=confidence, **claim_kwargs)

    # Build envelope
    unit = AKF(
        version="1.0",
        claims=[claim],
        agent=agent,
        model=model,
        tools=tools,
        session=session,
        classification="internal",
        inherit_classification=True,
        allow_external=False,
    )

    return unit


def stamp_file(
    filepath: str,
    *,
    model: Optional[str] = None,
    claims: Optional[List[str]] = None,
    trust_score: float = 0.7,
    agent: Optional[str] = None,
    classification: str = "internal",
    ai_generated: bool = True,
    evidence: Optional[list] = None,
    replay: Optional[Union[str, dict]] = None,
    sidecar: bool = False,
    **kwargs,
) -> AKF:
    """Stamp a file with AKF trust metadata.

    Creates an AKF unit from the provided claims and embeds it into
    the target file using the universal format layer.

    Args:
        filepath: Path to the file to stamp.
        model: AI model identifier (e.g. "gpt-4o").
        claims: List of claim strings to embed.
        trust_score: Default confidence for each claim (0.0-1.0).
        agent: Agent identifier.
        classification: Security classification label.
        ai_generated: Whether claims are AI-generated.
        evidence: List of evidence items (strings, dicts, or Evidence).
        sidecar: Write the metadata to ``<file>.akf.json`` instead of
            embedding it, even for formats that support embedding.
        **kwargs: Extra fields passed to each Claim.

    Returns:
        The created AKF unit.
    """
    claim_texts = claims or [f"Trust metadata for {filepath}"]

    evidence_objects = None
    if evidence is not None:
        evidence_objects = _to_evidence_list(evidence)

    claim_list = []
    for text in claim_texts:
        claim_kwargs = {
            "ai_generated": ai_generated,
            "source": kwargs.pop("source", "unspecified") if not claim_list else "unspecified",
            "authority_tier": kwargs.pop("authority_tier", 5 if ai_generated else 3) if not claim_list else (5 if ai_generated else 3),
            "verified": kwargs.pop("verified", False) if not claim_list else False,
        }
        if evidence_objects and not claim_list:
            claim_kwargs["evidence"] = evidence_objects
        if model:
            claim_kwargs["origin"] = Origin(type="ai", model=model)
        claim_kwargs.update(kwargs)  # extra Claim fields (kind, decay_half_life, ...)
        claim_list.append(
            Claim(content=text, confidence=trust_score, **claim_kwargs)
        )

    unit = AKF(
        version="1.0",
        claims=claim_list,
        agent=agent,
        model=model,
        classification=classification,
        inherit_classification=True,
        allow_external=False,
    )

    # Compute integrity hash of the file content before embedding
    import hashlib
    with open(filepath, "rb") as fh:
        file_hash = hashlib.sha256(fh.read()).hexdigest()[:16]
    unit = unit.model_copy(update={"integrity_hash": f"sha256:{file_hash}"})

    # Stamp-independent content hash so `akf check` can tell a fresh checkout
    # (new mtime, same content) from a real edit.
    from .fingerprint import content_fingerprint
    fp = content_fingerprint(filepath)
    if fp:
        unit = unit.model_copy(update={"meta": {**(unit.meta or {}), "content_hash": fp}})

    # Record first-degree local import hashes (Python files) so `akf check`
    # can flag staleness when a dependency changes, not just this file (#124).
    from .deps import resolve_local_deps, hash_source
    dep_hashes = resolve_local_deps(filepath)
    if dep_hashes:
        unit = unit.model_copy(update={"meta": {**(unit.meta or {}), "deps": dep_hashes}})

    # Pin cited sources (#129): when a claim's src resolves to a local file,
    # record its content hash so `akf check` can flag source_changed.
    base_dir = os.path.dirname(os.path.abspath(filepath))
    pinned = []
    for claim in unit.claims:
        h = hash_source(claim.source, base_dir)
        pinned.append(claim.model_copy(update={"src_hash": h}) if h else claim)
    unit = unit.model_copy(update={"claims": pinned})

    # Replay recipe (#128): record how to falsify the claim, with the input
    # closure fingerprint pinned at issuance so a later replay can tell
    # "confirmed against the original inputs" from "confirmed against drift".
    if replay is not None:
        from .deps import input_fingerprint
        from .models import Replay

        recipe = Replay(command=replay) if isinstance(replay, str) else Replay(**replay)
        recipe.input_hash = input_fingerprint(
            dep_hashes, [c.src_hash for c in unit.claims])
        ev = Evidence(
            type=parse_evidence_string(recipe.command).type,
            detail=f"replayable: {recipe.command}",
            timestamp=datetime.now(timezone.utc).isoformat(),
            replay=recipe,
        )
        first = unit.claims[0]
        updated = first.model_copy(update={"evidence": [*(first.evidence or []), ev]})
        unit = unit.model_copy(update={"claims": [updated, *unit.claims[1:]]})

    if sidecar:
        from .universal import create_sidecar as _create_sidecar
        _create_sidecar(filepath, unit.to_dict(compact=True))
        return unit

    # Embed into the file using universal format layer
    from .universal import embed as _embed
    _embed(filepath, metadata=unit.to_dict(compact=True))

    return unit
