"""Capability registry and strict compatibility checks."""

from __future__ import annotations

from dataclasses import dataclass

from vigil.agent.models import (
    ActionIntent,
    CapabilityManifest,
    DataClass,
    DomainValidationError,
    Effect,
    ExecutionClass,
    IdempotencySupport,
    PlanNode,
    RetryPolicy,
)
from vigil.agent.store import GovernanceStore


class CapabilityNotFoundError(LookupError):
    """登録されていない、または無効化された能力を要求した。"""


@dataclass(frozen=True, slots=True)
class CapabilitySelection:
    manifest: CapabilityManifest
    plan_node: PlanNode


class CapabilityRegistry:
    """Manifest を唯一の能力選択根拠として扱うレジストリ。"""

    def __init__(self, store: GovernanceStore) -> None:
        self.store = store

    def register(self, manifest: CapabilityManifest) -> CapabilityManifest:
        return self.store.register_capability(manifest)

    def resolve(self, capability_id: str, version: str) -> CapabilityManifest:
        manifest = self.store.capability(capability_id, version)
        if manifest is None:
            raise CapabilityNotFoundError(f"capability {capability_id}@{version} is not registered")
        return manifest

    def validate_intent(self, intent: ActionIntent) -> CapabilitySelection:
        manifest = self.resolve(intent.capability_id, intent.capability_version)
        if manifest.effect is not intent.effect:
            raise DomainValidationError("intent effect does not match capability manifest")
        if intent.data_class not in manifest.allowed_data_classes:
            raise DomainValidationError("intent data class is not allowed by capability manifest")
        plan_node = self.store.plan_node(intent.plan_node_id)
        if plan_node is None:
            raise DomainValidationError("intent references an unknown plan node")
        if intent.capability_id not in plan_node.capability_candidates:
            raise DomainValidationError("intent capability was not selected by the plan node")
        if intent.effect is not plan_node.effect:
            raise DomainValidationError("intent effect does not match its plan node")
        if manifest.verifier_id and manifest.verifier_id != plan_node.verifier_id:
            raise DomainValidationError("plan node verifier does not satisfy capability manifest")
        return CapabilitySelection(manifest=manifest, plan_node=plan_node)


def builtin_manifest_for_act(act_type: str) -> CapabilityManifest:
    """既存 Executor の act をv3契約へ写像する暫定の能力パック。

    実行実体は従来の Executor に委譲するが、選択・認可・証跡はすべて
    Capability Manifest 経由にする。新しいアダプタはこの関数を編集せず
    個別Manifestとして登録する。
    """
    effect_by_act = {
        "read": Effect.READ,
        "remember": Effect.WRITE,
        "schedule": Effect.WRITE,
        "sleep": Effect.READ,
        "speak": Effect.MESSAGE,
        "draft_letter": Effect.MESSAGE,
        "shell": Effect.WRITE,
        "edit": Effect.WRITE,
        "coding_edit": Effect.WRITE,
        "coding_test": Effect.WRITE,
        "git": Effect.WRITE,
        "spawn_deed": Effect.WRITE,
        "spawn_savant": Effect.WRITE,
        "delegate_specialist": Effect.READ,
        "kill": Effect.IRREVERSIBLE,
    }
    execution_by_act = {
        "shell": ExecutionClass.SANDBOX,
        "edit": ExecutionClass.SANDBOX,
        "coding_edit": ExecutionClass.SANDBOX,
        "coding_test": ExecutionClass.SANDBOX,
        "spawn_savant": ExecutionClass.SANDBOX,
        "read": ExecutionClass.INLINE,
        "remember": ExecutionClass.INLINE,
        "schedule": ExecutionClass.WORKER,
        "sleep": ExecutionClass.WORKER,
        "speak": ExecutionClass.WORKER,
        "draft_letter": ExecutionClass.WORKER,
        "git": ExecutionClass.WORKER,
        "spawn_deed": ExecutionClass.WORKER,
        "delegate_specialist": ExecutionClass.WORKER,
        "kill": ExecutionClass.WORKER,
    }
    effect = effect_by_act.get(act_type)
    if effect is None:
        raise CapabilityNotFoundError(f"no builtin capability contract for act {act_type!r}")
    # All side effects need durable de-duplication. Read operations receive the
    # same guarantee so a redelivered job cannot create confusing duplicate runs.
    return CapabilityManifest(
        id=f"builtin.{act_type}",
        version="1.0.0",
        description=f"Legacy Executor adapter for {act_type}",
        input_schema={"type": "object"},
        output_schema={"type": "object"},
        effect=effect,
        required_grants=("execute",) if effect is not Effect.READ else (),
        allowed_data_classes=(DataClass.PUBLIC, DataClass.PRIVATE),
        execution_class=execution_by_act[act_type],
        timeout_seconds=60,
        retry_policy=RetryPolicy(max_attempts=3, backoff="exponential"),
        idempotency=IdempotencySupport.REQUIRED,
        rollback="manual" if effect in {Effect.WRITE, Effect.IRREVERSIBLE} else "none",
        verifier_id="builtin.receipt",
    )


def register_builtin_capabilities(registry: CapabilityRegistry) -> None:
    for act_type in (
        "read", "remember", "schedule", "sleep", "speak", "draft_letter", "shell", "edit", "coding_edit", "coding_test", "git",
        "spawn_deed", "spawn_savant", "delegate_specialist", "kill",
    ):
        registry.register(builtin_manifest_for_act(act_type))
