"""Prometheus metrics registry (Section 28)."""

from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge

registry = CollectorRegistry(auto_describe=False)

vigil_tick_interval_seconds = Gauge(
    "vigil_tick_interval_seconds", "Current metronome interval in seconds", registry=registry
)
vigil_arousal = Gauge("vigil_arousal", "Current arousal in [0,1]", registry=registry)
vigil_sleep_pressure = Gauge(
    "vigil_sleep_pressure", "Current sleep pressure in [0,1]", registry=registry
)
vigil_fatigue = Gauge("vigil_fatigue", "Current fatigue in [0,1]", registry=registry)
vigil_obsession_active = Gauge(
    "vigil_obsession_active", "1 if an obsession lock is active, else 0", registry=registry
)

gateway_inbound_total = Counter(
    "gateway_inbound_total", "Inbound events normalized by the sensorium", registry=registry
)
gateway_chunk_groups_total = Counter(
    "gateway_chunk_groups_total", "Chunk groups tracked by the delivery router", registry=registry
)
provider_model_fetch_total = Counter(
    "provider_model_fetch_total", "Read-only provider model fetches", registry=registry
)
provider_proposal_total = Counter(
    "provider_proposal_total", "Model change proposals generated", registry=registry
)
executor_acts_total = Counter(
    "executor_acts_total", "Acts dispatched to the executor by type", ["type"], registry=registry
)
executor_receipts_total = Counter(
    "executor_receipts_total", "Execution receipts persisted", registry=registry
)
sleep_cycles_total = Counter("sleep_cycles_total", "Completed sleep cycles", registry=registry)
undercurrent_urges_total = Counter(
    "undercurrent_urges_total", "Urges emitted by the undercurrent", registry=registry
)
