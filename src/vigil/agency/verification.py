"""Structured verification for Engagement completion claims."""

from __future__ import annotations

import fnmatch
from pathlib import Path
from typing import Any

from vigil.agency.coding import WorktreeInspectionError, inspect_worktree
from vigil.agency.models import VerificationEvaluation, VerificationStatus
from vigil.agency.store import AgencyStore
from vigil.agent.models import new_domain_id, stable_digest


class VerificationEngine:
    """Evaluate explicit checks; never infer task completion from model confidence."""

    def __init__(self, *, store: AgencyStore) -> None:
        self.store = store

    def evaluate(
        self,
        *,
        engagement_id: str,
        claim: str,
        checks: list[dict[str, Any]],
        evidence_ids: tuple[str, ...],
        remaining_uncertainty: tuple[str, ...] = (),
    ) -> VerificationEvaluation:
        if not checks:
            checks = [{"name": "verification_spec", "status": "not_run", "reason": "No checks were configured."}]
        normalized = tuple(self._normalize_check(check) for check in checks)
        statuses = {item["status"] for item in normalized}
        if "failed" in statuses:
            verdict = VerificationStatus.FAILED
        elif "blocked" in statuses:
            verdict = VerificationStatus.BLOCKED
        elif statuses == {"passed"} and not remaining_uncertainty:
            verdict = VerificationStatus.VERIFIED
        else:
            verdict = VerificationStatus.PARTIALLY_VERIFIED
        # A verification is only evidence-backed when it references either a
        # tool run/artifact or a previously saved observation.  A synthetic
        # evaluation id is not acceptable evidence for itself.
        required_evidence = tuple(dict.fromkeys(evidence_ids))
        if not required_evidence:
            required_evidence = (f"verification-input:{stable_digest(normalized)[:24]}",)
        evaluation = VerificationEvaluation(
            id=new_domain_id("veval"), engagement_id=engagement_id, claim=claim,
            status=verdict, checks=normalized, evidence_ids=required_evidence,
            remaining_uncertainty=remaining_uncertainty,
        )
        return self.store.save_verification(evaluation)

    def coding_review(
        self,
        *,
        engagement_id: str,
        workspace: Path,
        expected_paths: tuple[str, ...],
        max_changed_files: int,
        max_diff_lines: int,
        evidence_ids: tuple[str, ...],
        test_checks: list[dict[str, Any]],
    ) -> VerificationEvaluation:
        """Build a deterministic final review from a Git worktree and test receipts."""
        try:
            state = inspect_worktree(workspace)
        except WorktreeInspectionError as exc:
            return self.evaluate(
                engagement_id=engagement_id,
                claim="Coding change completion review",
                checks=[
                    {
                        "name": "git_review",
                        "status": "blocked",
                        "reason": f"Unable to inspect Git state: {type(exc).__name__}",
                    }
                ],
                evidence_ids=evidence_ids,
                remaining_uncertainty=("Final Git review could not run.",),
            )
        changed = list(state.changed_paths)
        path_check = {
            "name": "authorized_paths",
            "status": "passed"
            if all(any(fnmatch.fnmatchcase(path, pattern) for pattern in expected_paths) for path in changed)
            else "failed",
            "detail": {"changed": changed, "expected": list(expected_paths)},
        }
        file_count = {
            "name": "changed_file_budget", "status": "passed" if len(changed) <= max_changed_files else "failed",
            "detail": {"changed_file_count": len(changed), "limit": max_changed_files},
        }
        line_count = {
            "name": "diff_line_budget", "status": "passed" if state.diff_lines <= max_diff_lines else "failed",
            "detail": {"diff_lines": state.diff_lines, "limit": max_diff_lines},
        }
        return self.evaluate(
            engagement_id=engagement_id, claim="Coding change completion review",
            checks=[path_check, file_count, line_count, *test_checks], evidence_ids=evidence_ids,
            remaining_uncertainty=tuple(
                check.get("reason", check.get("name", "unknown"))
                for check in test_checks if check.get("status") in {"not_run", "blocked"}
            ),
        )

    @staticmethod
    def _normalize_check(check: dict[str, Any]) -> dict[str, Any]:
        name = str(check.get("name", "unnamed_check"))
        status = str(check.get("status", "not_run"))
        if status not in {"passed", "failed", "not_run", "blocked"}:
            status = "blocked"
        result: dict[str, Any] = {"name": name, "status": status}
        for key in ("reason", "detail", "tool_run_id", "artifact_id"):
            if key in check:
                result[key] = check[key]
        return result
