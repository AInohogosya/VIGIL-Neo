# 04. 認知 Runtime

## Sensorium と Metronome

`Sensorium` は全 surface/channel input の単一入口です。`normalize(source, channel, context_key, salience, payload, dedup_key)` が ISO timestamp、event ID、redacted payload を補い `SensorEvent` を作ります。`emit` は dedup key を確認して internal async queue と subscriber queue に入れます。`drain_once(limit=256)` は FIFO、`pending_count()` は queue 長です。Sensorium 自体は LLM を呼びません。

Metronome interval は次式です。

> `interval = min + (max - min) * (1 - clamp(arousal, 0, 1))`

既定 min/max は 2/60 秒です。`run` は stop を確認し、pause 中は 0.1 秒 sleep して tick を作らず、arousal/pending/obsession provider から `Tick` を作って handler を await します。resilient mode は handler exception を log して次 beat を続けます。`CancelledError` は必ず再送出します。

Vitals は drives（curiosity/craft/order/grudge/beauty/company/consequence/understanding）、mood、arousal、fatigue、sleep pressure、obsession flag を持ちます。event feed、drift、EMA mood update、arousal/sleep pressure update を行い、snapshot/save/load を提供します。

## Bazaar と Cortex

`Focus` は `focus_id/title/salience/drive_alignment/urgency/cost/source/payload/deadline` を持ちます。Bazaar は veto でなければ最大 bid を選び、obsession を優先します。`Focus` は context persistence のため dict round-trip します。obsession threshold は `.90` です。

`Cortex(llm=None, parse_retries=10)` は injected async completion を使います。prompt は focus、vitals、recent redacted Loom、related memory、enabled tools/permission、continuation の tool result を含みます。正常出力は次の JSON object です。

```json
{"thought":"観察","reasoning":"判断理由","acts":[{"type":"read","reason":"確認","params":{"path":"README.md"}}]}
```

parser は raw JSON と fenced JSON を許容し、Act を復元して validate します。上限まで correction hint を使って retry し、最終的に構造化できなければ plain murmur string とします。raw provider output を直接 action にしてはいけません。

## VigilCore lifecycle

constructor は demesne root、memory、sensorium、loom、creed、metronome、vitals、bazaar、cortex、executor、optional clock/sleep runner を注入します。state は `last_tick_id/last_tick_iso/obsession_focus/tick_count/last_sleep_iso`、recent context key は最大 16 件です。

`start()` は state/context restore 後に Loom へ `core started` を追記します。`stop()` は idempotent で、thought task を最大約 2 秒 shield して待ち、残れば cancel し、state/context を保存して `core stopped cleanly` を追記します。`pause()` は future tick を止めるだけで in-flight action を cancel せず、`resume()` が解除します。

## Tick algorithm

1. paused/stopped を確認し、tick/vitals metrics を更新する。
2. Sensorium を drain し、event を Loom、context registry、Focus candidate へ反映する。
3. open urge、due vow、user event 等を Bazaar で選ぶ。候補なしなら checkpoint して return。
4. obsession を enter し、Cortex thought task を開始する。同一 focus の二重実行はしない。
5. Thought を Loom に書き、acts を順番に実行する。continuation はモデルが act を提案しなくなる（タスク完結）まで続く。既定では act 数上限はない。運用者は `core.max_acts_per_thought` で明示的な上限を設定できる（0 = 無制限）。能力はメッセージの構造に依存しない。
6. non-speak Receipt は `{stdout, stderr, output, exit_code, ok, error}` にし、次 prompt へ渡す。`{{tool_output}}`、`{{shell_output}}`、`{{tool_result}}`、`{{shell_result}}` を再帰置換する。
7. handler 外の exception も synthetic failure Receipt にし、残り act を可能な限り続ける。
8. user focus が provider/parse failure で reply を得られず、明示的な no-reply でなければ fallback `I’m here, but I couldn’t process that fully. Please try again.` を speak する。
9. focus/obsession を exit し checkpoint する。

no-reply は `don't reply`、`do not reply`、`no response`、`stay silent` 等の狭い明示 pattern だけです。

## Background cognition

| subsystem | contract |
|---|---|
| Undercurrent | random walk/anomaly/grudge/bisociation probe から Urge を emit |
| SleepPipeline | settling → sifting → consolidation → rem → waking。dream grammar は recombination/counterfactual/nightmare_analysis/abstract_synthesis |
| Gardener | kiln artifact promotion と期限切れ tombstone |
| GrudgeRegistry | root cause/verification/regression test/lessons artifact を管理 |
| SavantSupervisor | specialist subprocess を起動し distillate schema を検証 |
| Forge | Git worktree Brane の spawn/commit/reckoning/tombstone |

sleep stage failure は cycle 全体を落とさず、report/Loom に error を残して可能な後段を継続します。
