"""Execution service for VIGIL's product-grade specialist subagents."""
from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from vigil.common.naming import new_id
from vigil.specialists.models import Actor, Evidence, SpecialistResult, SpecialistTask
from vigil.specialists.policy import (
    TASK_TYPES,
    SpecialistPolicyError,
    requires_review,
    validate_task,
)
from vigil.specialists.prompts import PROMPT_VERSION, build_prompt
from vigil.specialists.store import SpecialistStore

# Two provider request windows plus retry backoff, while remaining below the dashboard's 90s wait.
SPECIALIST_GENERATION_TIMEOUT_SECONDS = 75.0
# External executors (e.g. the Flamingo browser agent) manage their own internal
# budget; this ceiling only bounds a wedged subprocess.
SPECIALIST_EXECUTION_TIMEOUT_SECONDS = 620.0

Completion = Callable[[str, str], Awaitable[str]]
AuditObserver = Callable[[dict[str, Any]], None]
DomainExecutor = Callable[[SpecialistTask], Awaitable[dict[str, Any]]]


class SpecialistService:
    """Run bounded workflows with VIGIL's approved provider registry.

    This service has no provider credentials and no external side-effect adapter.
    It can generate drafts, evidence-led analyses, plans, and review artifacts only.
    """

    def __init__(
        self,
        *,
        memory: Any,
        complete: Completion | None = None,
        audit_observer: AuditObserver | None = None,
        executors: Mapping[str, DomainExecutor] | None = None,
    ) -> None:
        self.store = SpecialistStore(memory.db)
        self._complete = complete
        self._audit_observer = audit_observer
        self._executors: dict[str, DomainExecutor] = dict(executors or {})

    @property
    def enabled(self) -> bool:
        return self._complete is not None

    def set_audit_observer(self, observer: AuditObserver | None) -> None:
        """Attach a non-blocking consumer for durable specialist audit events."""
        self._audit_observer = observer

    def _audit(self, **kwargs: Any) -> None:
        event = self.store.audit(**kwargs)
        observer = self._audit_observer
        if observer is None:
            return
        try:
            observer(dict(event))
        except Exception:
            # Log visibility must never interrupt a bounded specialist workflow.
            return

    async def run(
        self,
        *,
        domain: str,
        task_type: str,
        actor: Actor,
        payload: dict[str, Any],
        evidence: list[Evidence],
        risk_level: str = "medium",
        correlation_id: str = "",
    ) -> SpecialistResult:
        task = SpecialistTask(
            task_id=new_id("specialist"),
            domain=domain,  # type: ignore[arg-type]
            task_type=task_type,
            actor=actor,
            input=payload,
            evidence=evidence,
            risk_level=risk_level,
        )
        try:
            validate_task(task)
        except (KeyError, SpecialistPolicyError) as exc:
            self._audit(
                tenant_id=actor.tenant_id,
                actor_id=actor.actor_id,
                event_type="task.rejected",
                outcome="denied",
                domain=domain,
                correlation_id=correlation_id,
                detail={"task_type": task_type, "reason": str(exc)},
            )
            raise SpecialistPolicyError(str(exc)) from exc

        self.store.create_task(task)
        self._audit(
            tenant_id=actor.tenant_id,
            actor_id=actor.actor_id,
            event_type="task.started",
            outcome="allowed",
            task_id=task.task_id,
            domain=domain,
            correlation_id=correlation_id,
            detail={"task_type": task_type, "prompt_version": PROMPT_VERSION},
        )
        try:
            executor = self._executors.get(task.domain)
            if executor is not None:
                output = await asyncio.wait_for(executor(task), SPECIALIST_EXECUTION_TIMEOUT_SECONDS)
            else:
                output = await self._generate(task)
            output = self._enforce_invariants(task, output)
            review_required = requires_review(task.domain, task.task_type)
            result = SpecialistResult(
                task_id=task.task_id,
                status="needs_review" if review_required else "completed",
                output=output,
                evidence=evidence,
                warnings=self._warnings(task),
                review_required=review_required,
            )
            self.store.complete_task(result)
            self._audit(
                tenant_id=actor.tenant_id,
                actor_id=actor.actor_id,
                event_type="task.completed",
                outcome="success",
                task_id=task.task_id,
                domain=domain,
                correlation_id=correlation_id,
                detail={"task_type": task_type, "review_required": review_required},
            )
            return result
        except Exception as exc:
            self.store.fail_task(task.task_id, f"{type(exc).__name__}: {exc}")
            self._audit(
                tenant_id=actor.tenant_id,
                actor_id=actor.actor_id,
                event_type="task.failed",
                outcome="failure",
                task_id=task.task_id,
                domain=domain,
                correlation_id=correlation_id,
                detail={"task_type": task_type, "error": type(exc).__name__},
            )
            raise

    async def _generate(self, task: SpecialistTask) -> dict[str, Any]:
        if self._complete is None:
            raise RuntimeError("specialist provider is not configured")
        prompt = build_prompt(task, self._deterministic_values(task))
        raw = await asyncio.wait_for(
            self._complete(prompt, "specialists"), timeout=SPECIALIST_GENERATION_TIMEOUT_SECONDS
        )
        return self._parse_json(raw)

    @staticmethod
    def _parse_json(raw: str) -> dict[str, Any]:
        """Return the first complete JSON object, never a nested child object."""
        text = raw.strip()
        try:
            direct = json.loads(text)
        except json.JSONDecodeError:
            direct = None
        if isinstance(direct, dict):
            return direct
        decoder = json.JSONDecoder()
        for offset, character in enumerate(text):
            if character != "{":
                continue
            try:
                value, _ = decoder.raw_decode(text[offset:])
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                return value
        raise ValueError("specialist model did not return a JSON object")

    @staticmethod
    def _deterministic_values(task: SpecialistTask) -> dict[str, Any]:
        if task.domain != "sales" or task.task_type != "proposal_draft":
            return {}
        unit_price = float(task.input.get("unit_price", 0))
        quantity = int(task.input.get("quantity", 0))
        discount = float(task.input.get("approved_discount_percent", 0))
        if unit_price < 0 or quantity <= 0 or not 0 <= discount <= 100:
            raise ValueError("proposal pricing needs unit_price >= 0, quantity > 0, discount 0..100")
        return {
            "pricing_draft": {
                "currency": str(task.input.get("currency", "JPY")),
                "unit_price": unit_price,
                "quantity": quantity,
                "discount_percent": discount,
                "total": round(unit_price * quantity * (1 - discount / 100), 2),
                "calculated_by": "vigil_deterministic_pricing",
            }
        }

    def _enforce_invariants(self, task: SpecialistTask, output: dict[str, Any]) -> dict[str, Any]:
        if task.domain == "sales" and task.task_type == "proposal_draft":
            proposal = output.setdefault("proposal", {})
            if not isinstance(proposal, dict):
                raise ValueError("sales proposal output must be an object")
            proposal["pricing_draft"] = self._deterministic_values(task)["pricing_draft"]
        if task.domain == "cybersecurity":
            actions = output.get("response_actions", [])
            if isinstance(actions, list):
                for action in actions:
                    if isinstance(action, dict):
                        action["execution"] = "proposal_only"
        if task.domain == "medical":
            output["review_required"] = True
            output["medical_boundary"] = (
                "Clinical decision support only; no diagnosis, prescription change, final triage, or EHR write."
            )
        if task.domain == "coding":
            output["apply_status"] = self._normalize_coding_edits(output)
        if task.domain == "code_tester":
            output["execution_status"] = "analysis_only_not_executed"
            if output.get("verdict") not in {"defects_found", "likely_robust", "cannot_assess"}:
                output["verdict"] = "cannot_assess"
        if task.domain == "flamingo":
            output.setdefault("agent", "flamingo")
            output.setdefault("unknowns", [])
        if task.domain == "research":
            self._validate_research_citations(task, output)
        return output

    @staticmethod
    def _normalize_coding_edits(output: dict[str, Any]) -> str:
        """Validate requested file edits; only the executor may apply them.

        Returns "ready_to_apply" when the specialist returned well-formed
        file_edits for materialization, otherwise "draft_only". Bounds mirror
        savant artifacts: at most 8 files, 120k characters each.
        """
        edits = output.get("file_edits")
        if not edits:
            output.pop("file_edits", None)
            return "draft_only"
        if not isinstance(edits, list):
            raise ValueError("coding file_edits must be a list of {path, content} objects")
        if len(edits) > 8:
            raise ValueError("coding file_edits exceeds the 8-file bound")
        normalized: list[dict[str, str]] = []
        for edit in edits:
            if not isinstance(edit, dict):
                raise ValueError("coding file_edits must be a list of {path, content} objects")
            path = str(edit.get("path", "")).strip()
            content = edit.get("content", "")
            if not path or len(path) > 512:
                raise ValueError("coding file_edits entries require a bounded path")
            if not isinstance(content, str) or len(content) > 120_000:
                raise ValueError("coding file_edits content must be text within 120000 characters")
            normalized.append({"path": path, "content": content})
        output["file_edits"] = normalized
        return "ready_to_apply"

    @staticmethod
    def _validate_research_citations(task: SpecialistTask, output: dict[str, Any]) -> None:
        known = {item.evidence_id: item for item in task.evidence}
        ledger = output.get("claim_ledger", [])
        if not isinstance(ledger, list):
            raise ValueError("research output claim_ledger must be a list")
        for claim in ledger:
            if not isinstance(claim, dict):
                raise ValueError("research claim must be an object")
            citations = claim.get("citations", [])
            if not isinstance(citations, list):
                raise ValueError("research claim citations must be a list")
            for citation in citations:
                if not isinstance(citation, dict):
                    raise ValueError("research citation must be an object")
                source = known.get(str(citation.get("evidence_id", "")))
                if source is None or not source.locator or not str(citation.get("locator", "")):
                    raise ValueError("research citations require known evidence and reproducible locator")

    @staticmethod
    def _warnings(task: SpecialistTask) -> list[str]:
        warnings: list[str] = []
        if not task.evidence:
            warnings.append("根拠資料が未接続です。重要な主張は未確認としてレビューしてください。")
        by_domain = {
            "sales": "外部送信、CRM書込み、価格・割引・契約の確定は実行されません。",
            "cybersecurity": "隔離・停止・遮断は提案のみで、本機能から実行されません。",
            "medical": "医療者が原記録・根拠・不確実性を確認し、最終判断してください。",
            "coding": "file_edits は実行サンドボックス経由でワークスペース内のファイルにのみ適用されます。コマンド実行、秘密情報へのアクセス、デプロイは実行されません。",
            "code_tester": "テストは設計と下書きのみです。テストの実行、ファイル変更、コマンド実行は行われません。予測された欠陥は実行して確認するまで確定ではありません。",
            "flamingo": "ブラウザ操作はローカルのFlamingoエージェントが実行します。ブラウザウィンドウが表示されます（VIGIL_FLAMINGO_HEADLESS=1で非表示）。任意のサイトを開けますが、CAPTCHA回避や認証情報入力は行いません。結果は実行レシートの通りです。",
        }
        if task.domain in by_domain:
            warnings.append(by_domain[task.domain])
        return warnings

    def request_approval(
        self,
        *,
        tenant_id: str,
        task_id: str,
        actor: Actor,
        action_type: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        stored = self.store.get_task(tenant_id, task_id)
        if stored is None:
            raise KeyError("specialist task not found")
        if stored["actor_id"] != actor.actor_id:
            raise ValueError("only the task requester can request an approval")
        task = SpecialistTask(
            task_id=task_id,
            domain=stored["domain"],  # type: ignore[arg-type]
            task_type=stored["task_type"],
            actor=actor,
            input=stored["input_json"],
        )
        approval = self.store.create_approval(task, action_type, payload)
        self._audit(
            tenant_id=tenant_id,
            actor_id=actor.actor_id,
            event_type="approval.requested",
            outcome="success",
            task_id=task_id,
            domain=task.domain,
            detail={
                "approval_id": approval.approval_id,
                "action_type": action_type,
                "task_type": task.task_type,
            },
        )
        return approval.to_dict()

    def decide_approval(self, *, actor: Actor, approval_id: str, approved: bool, reason: str = "") -> bool:
        decided = self.store.decide_approval(actor.tenant_id, approval_id, actor, approved, reason)
        self._audit(
            tenant_id=actor.tenant_id,
            actor_id=actor.actor_id,
            event_type="approval.decided",
            outcome="success" if decided else "denied",
            detail={"approval_id": approval_id, "approved": approved},
        )
        return decided

    def snapshot(self, *, actor: Actor, domain: str | None = None) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "domains": list(TASK_TYPES),
            "tasks": self.store.list_tasks(actor.tenant_id, domain),
            "pending_approvals": self.store.list_approvals(actor.tenant_id),
            "audit": self.store.recent_audit(actor.tenant_id),
        }

    @staticmethod
    def parse_evidence(payload: list[dict[str, Any]] | None) -> list[Evidence]:
        result: list[Evidence] = []
        for item in payload or []:
            excerpt = str(item.get("excerpt", ""))
            if not excerpt or len(excerpt) > 12_000:
                raise ValueError("evidence excerpt is required and must be <= 12000 characters")
            confidence = float(item.get("confidence", 0))
            if not 0 <= confidence <= 1:
                raise ValueError("evidence confidence must be between 0 and 1")
            result.append(
                Evidence(
                    evidence_id=str(item.get("id") or new_id("evidence")),
                    source_type=str(item.get("source_type") or "local"),
                    source_uri=str(item.get("source_uri") or "local://manual"),
                    excerpt=excerpt,
                    locator=str(item.get("locator") or ""),
                    confidence=confidence,
                    content_hash=str(item.get("content_hash") or ""),
                    relation=str(item.get("relation") or "supports"),
                )
            )
        return result
