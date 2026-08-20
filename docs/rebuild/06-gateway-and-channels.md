# 06. Gateway と外部チャネル

Gateway は external input を `SensorEvent` にする intake と、Threshold を通過した `Letter` を adapter に送る outbound を担います。channel 固有の HTTP、署名、暗号化は adapter/Web handler に閉じ、Core は channel API を直接知りません。

## Adapter と intake

adapter は channel 名、`parse_inbound(raw)`、`send_chunk(text, context_key, silent, group)` を持ちます。parse は raw payload を、少なくとも context key、sender/external ID、message text、dedup key、salience を持つ dictionary に変換します。send は channel 固有 message reference を返します。

| channel | intake | 固有要件 |
|---|---|---|
| Telegram | long polling / webhook | Bot API、optional sender allowlist |
| Discord | signed interaction | Ed25519 verify、PING は type 1 response |
| WhatsApp | GET verify + POST webhook | verify token/challenge、sender 記録 |
| WeChat | GET verify + POST XML | signature、optional AES encrypt/decrypt |
| CLI/CUI/Web | in-process | speak sink が transcript/UI event へ渡す |

`Gateway.receive` は adapter 存在を確認し、Sensorium normalize/emit を呼んで accepted/event ID を返します。Core の execution 完了は待ちません。external body は untrusted input とし、size、署名、JSON/XML、event ID を検証してから redaction します。

## Queue、chunking、delivery

`DeliveryQueue` の async API は start/push/pop/deadletter/pending です。`build_queue(auto|redis|memory)` は利用可能な Redis client から RedisStreamsQueue を作り、失敗時は warning の後 MemoryQueue に degrade します。MemoryQueue は asyncio queue と optional JSONL deadletter sweep を使います。

`chunk_text(text, limit)` は paragraph、newline、sentence、hard split の順で分割します。limit は Telegram 4,000、Discord 2,000、WhatsApp 4,096、WeChat 2,048、CLI/CUI 60,000 文字です。one chunk は single、Telegram 2–3 chunk は reply_chain_silent、thread-capable channel の 4 chunk 以上は thread、それ以外は document または single です。

`Gateway.deliver(letter)` は Threshold を再評価し、context key の先頭 segment から adapter を選びます。各 chunk は最大 10 回、`0.5 * attempt` 秒の backoff で retry します。失敗試行は letter attempts を更新し、全 chunk 成功時だけ status を delivered、delivered_at を更新します。

## Threshold、Ack、identity

Threshold は pressure が空/未知、body 空、consent false、quiet hours（default 22:00–08:00）、日次 delivered budget 超過、social debt 超過、同 context の直近送信から 60 分未満を拒否します。成功 Letter は最初に draft として SQLite に stage します。

`ResponseCoordinator(timeout=8.0)` は context ごとの delayed ack を持ち、final response が先なら pending ack を suppress します。ack failure は answer を落としません。

IdentityService は identities/channel_links/challenge_tokens を使います。canonical identity と `(channel, external_id)` は一意です。challenge verify は未使用かつ未期限切れ token だけを accept し used timestamp を記録します。

## Webhook

web server は `hearth/loom/webhook_seen.txt` の末尾最大 10,000 ID を復元し、seen ID を append します。body 上限は 64 KiB。signature failure は 401/403、payload error は 400、gateway 不在は 503、duplicate は成功の ignored response とします。server 自身は tunnel/TLS/public ingress を提供しません。
