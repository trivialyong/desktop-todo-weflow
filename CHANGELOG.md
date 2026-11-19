# Changelog

All notable user-facing changes are recorded here.

## v0.1.1 — 2026-11-19

- Made the WeFlow range regression test independent of the runner's local time zone so public Windows builds validate consistently.

## v0.1.0 — 2026-11-19

- First public release of the portable Windows desktop todo app.
- Added a persistent desktop window, system-tray controls, completed-task folding, repeat rules and image attachments.
- Added four-priority color sequence: red, orange, blue and white.
- Added local, token-protected Agent API with idempotent batch writes.
- Added optional read-only WeFlow MCP integration and raw group-message preview.
- Added validation recovery for AI output that includes an end time without a start time: the incomplete time range is ignored and the task remains untimed.
