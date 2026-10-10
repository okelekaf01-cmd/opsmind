"""Deterministic Phase-B acceptance-contract verifier.

The verifier intentionally has no model dependency.  A composition root may
inject a stricter verifier, but success remains gated by this stable contract.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Protocol

from .models import ArtifactConflict, Step, VerifierDecision


@dataclass(frozen=True)
class CompiledAcceptanceContract:
    version: str
    require_output: bool
    required_output_keys: tuple[str, ...]
    required_evidence_refs: tuple[str, ...]
    allowed_output_keys: tuple[str, ...] | None


@dataclass(frozen=True)
class VerificationOutcome:
    decision: VerifierDecision
    contract_version: str
    checks: Mapping[str, Any]
    reason: str | None = None


class TaskVerifier(Protocol):
    def verify(
        self,
        *,
        contract: Mapping[str, Any],
        steps: tuple[Step, ...],
        conflicts: tuple[ArtifactConflict, ...] = (),
    ) -> VerificationOutcome: ...


def compile_acceptance_contract(contract: Mapping[str, Any] | None) -> CompiledAcceptanceContract:
    """Normalize the public contract into a deterministic, versioned form."""
    source = dict(contract or {})
    required_keys = source.get("required_output_keys", ())
    evidence_refs = source.get("required_evidence_refs", ())
    allowed_keys = source.get("allowed_output_keys")
    if not isinstance(required_keys, (list, tuple)) or not all(isinstance(key, str) for key in required_keys):
        raise ValueError("required_output_keys must be a sequence of strings")
    if not isinstance(evidence_refs, (list, tuple)) or not all(isinstance(ref, str) for ref in evidence_refs):
        raise ValueError("required_evidence_refs must be a sequence of strings")
    if allowed_keys is not None and (not isinstance(allowed_keys, (list, tuple)) or not all(isinstance(key, str) for key in allowed_keys)):
        raise ValueError("allowed_output_keys must be a sequence of strings")
    return CompiledAcceptanceContract(
        version=str(source.get("version", "acceptance-contract/v1")),
        require_output=bool(source.get("require_output", True)),
        required_output_keys=tuple(sorted(set(required_keys))),
        required_evidence_refs=tuple(sorted(set(evidence_refs))),
        allowed_output_keys=tuple(sorted(set(allowed_keys))) if allowed_keys is not None else None,
    )


class DeterministicVerifier:
    """Checks output shape and evidence references without trusting worker claims."""

    def verify(self, *, contract: Mapping[str, Any], steps: tuple[Step, ...], conflicts: tuple[ArtifactConflict, ...] = ()) -> VerificationOutcome:
        compiled = compile_acceptance_contract(contract)
        checks: dict[str, Any] = {"structure": [], "evidence": [], "output": []}
        open_conflicts = [conflict.artifact_key for conflict in conflicts if conflict.status == "OPEN"]
        checks["structure"].append({"name": "artifact_conflicts", "passed": not open_conflicts, "open": open_conflicts})
        if open_conflicts:
            return VerificationOutcome(VerifierDecision.NEED_MORE_EVIDENCE, compiled.version, checks, "artifact conflicts require verifier resolution")
        outputs = [step.output for step in steps if step.output is not None]
        if compiled.require_output and not outputs:
            checks["structure"].append({"passed": False, "name": "output_present"})
            return VerificationOutcome(VerifierDecision.NEED_MORE_EVIDENCE, compiled.version, checks, "no step output was produced")
        checks["structure"].append({"passed": True, "name": "output_present"})
        merged: dict[str, Any] = {}
        evidence: set[str] = set()
        for output in outputs:
            if not isinstance(output, Mapping):
                checks["structure"].append({"passed": False, "name": "output_mapping"})
                return VerificationOutcome(VerifierDecision.FAIL, compiled.version, checks, "step output is not an object")
            merged.update(output)
            refs = output.get("evidence_refs", ())
            if isinstance(refs, (list, tuple)):
                evidence.update(str(ref) for ref in refs)
            evidence_id = output.get("evidence_id")
            if evidence_id is not None:
                evidence.add(str(evidence_id))
            artifacts = output.get("artifacts", ())
            if isinstance(artifacts, Mapping):
                evidence.update(str(value) for value in artifacts.values())
            elif isinstance(artifacts, (list, tuple)):
                for artifact in artifacts:
                    if isinstance(artifact, Mapping):
                        identifier = artifact.get("artifact_id") or artifact.get("id") or artifact.get("ref")
                        if identifier is not None:
                            evidence.add(str(identifier))
                    else:
                        evidence.add(str(artifact))
        missing_keys = [key for key in compiled.required_output_keys if key not in merged]
        checks["output"].append({"name": "required_output_keys", "passed": not missing_keys, "missing": missing_keys})
        if missing_keys:
            return VerificationOutcome(VerifierDecision.NEED_MORE_EVIDENCE, compiled.version, checks, "required output fields are missing")
        if compiled.allowed_output_keys is not None:
            unexpected = sorted(set(merged) - set(compiled.allowed_output_keys) - {"evidence_refs"})
            checks["output"].append({"name": "allowed_output_keys", "passed": not unexpected, "unexpected": unexpected})
            if unexpected:
                return VerificationOutcome(VerifierDecision.FAIL, compiled.version, checks, "output contains fields outside the contract")
        missing_evidence = [ref for ref in compiled.required_evidence_refs if ref not in evidence]
        checks["evidence"].append({"name": "required_evidence_refs", "passed": not missing_evidence, "missing": missing_evidence})
        if missing_evidence:
            return VerificationOutcome(VerifierDecision.NEED_MORE_EVIDENCE, compiled.version, checks, "required evidence is absent")
        return VerificationOutcome(VerifierDecision.PASS, compiled.version, checks)
