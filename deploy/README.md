# Deploy examples

VIGIL can run as a background service. `vigil env setup` (step `s07.services`)
generates ready-to-use units inside your Demesne at
`<demesne>/deploy/units/` — **generated, never auto-enabled**. These files are
that same output with placeholder paths, so you can see what to expect.

Enable and start services only after explicit consent — VIGIL never does that
for you.

## systemd (Linux)

`vigil-core.service`:

```ini
[Unit]
Description=VIGIL core service
After=network.target

[Service]
Type=simple
User=vigil
Group=vigil
WorkingDirectory=/var/lib/vigil
ExecStart=/var/lib/vigil/.venv/bin/python -m vigil.cli run
Restart=on-failure
RestartSec=5
Environment=VIGIL_CONFIG=/var/lib/vigil/hearth/config.yaml

[Install]
WantedBy=multi-user.target
```

Install with:

```sh
sudo cp <demesne>/deploy/units/vigil-core.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now vigil-core
```

## launchd (macOS)

`vigil-core.plist` (label `eng.vigil.core`):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>eng.vigil.core</string>
  <key>ProgramArguments</key>
  <array><string>/Users/you/.local/share/vigil/.venv/bin/python</string><string>-m</string><string>vigil.cli</string><string>run</string></array>
  <key>WorkingDirectory</key><string>/Users/you/.local/share/vigil</string>
  <key>RunAtLoad</key><false/>
  <key>KeepAlive</key><true/>
  <key>EnvironmentVariables</key>
  <dict><key>VIGIL_CONFIG</key><string>/Users/you/.local/share/vigil/hearth/config.yaml</string></dict>
</dict>
</plist>
```

Load with:

```sh
launchctl load <demesne>/deploy/units/vigil-core.plist
```

## Notes

- The generated units mirror the four components (`core`, `gateway`,
  `executor`, `cui`); the examples above show the essential `core` unit.
- The headless mode is `vigil run`; the chat interface needs a terminal and
  is not meant for background services.
- Unattended HIGH-risk acts are refused by the default policy; pair a
  background service with explicit operator approval tooling before enabling
  it.

## Signed webhook receiver

The dashboard remains a localhost-only operator surface. WhatsApp, WeChat, and
Discord interaction callbacks must use the separate receiver, which exposes only
signed webhook routes and does not serve dashboard HTML or APIs:

```bash
vigil webhooks --host 127.0.0.1 --port 8788
```

Place a TLS-terminating reverse proxy in front of this listener and publish only
`/webhook/whatsapp`, `/webhook/wechat`, and `/webhook/discord`. Do not publish
the dashboard port.
A non-local bind is refused unless the operator explicitly supplies
`--tls-proxy`; that flag is a confirmation, not TLS itself. Configure the public
HTTPS callback URL in each provider only after the proxy is working and the
corresponding secret, signature key, and allowlist have been configured.

Discord ordinary bot messages are received through the Discord Gateway rather
than this HTTP receiver; the `/webhook/discord` route handles signed
interactions (slash commands and the `PING` handshake) instead. Enable the Guild Messages and Message Content intents
in the Discord Developer Portal, then configure `discord.allowed_channels` (or
`VIGIL_DISCORD_CHANNELS`) with the allowed channel snowflakes.
