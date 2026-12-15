# Changelog

All notable user-facing changes are recorded here.

## v0.1.2 — 2026-12-15

- Completed tasks can now be deleted directly: hover a row for its `×` button (completed rows keep a subtle `×` cue), right-click a row, press `Delete`, or use “清空已完成” in the completed group header. Bulk and single deletions are soft-deleted atomically and can be undone with `Ctrl+Z` (without overriding text undo inside input boxes) or the menu.
- Added lively interaction feedback: animated row hover/press highlights with smooth time-label glide, keyboard focus outlines, soft flashes after adding, completing or restoring tasks, checkmark icons, pressed button states, left-aligned completed section header, and fading toast messages.
- Hardened system-tray hide, restore and exit handling. Closing the board always hides it to the tray (or keeps a taskbar button when the tray is unavailable) instead of leaving a headless process; the tray icon is restored after Explorer restarts, the board comes back if the tray disappears while hidden, quitting from the tray with unsaved dialogs reveals them cleanly before prompting, and Windows logoff/shutdown (`commitDataRequest`) is respected.
- Fixed opening the data directory, API docs and other local paths on Windows by initializing COM STA and using the Windows shell's folder verb first (passing parent working directory for files). This avoids spawning an `explorer.exe` child from the embedded Python host—which could fail with `explorer.exe - Application Error (0xc0000142)`—falls back to `%WINDIR%\explorer.exe` started in `%WINDIR%`, and reports accurate shell error codes.

## v0.1.1 — 2026-11-19

- Made the WeFlow range regression test independent of the runner's local time zone so public Windows builds validate consistently.

## v0.1.0 — 2026-11-19

- First public release of the portable Windows desktop todo app.
- Added a persistent desktop window, system-tray controls, completed-task folding, repeat rules and image attachments.
- Added four-priority color sequence: red, orange, blue and white.
- Added local, token-protected Agent API with idempotent batch writes.
- Added optional read-only WeFlow MCP integration and raw group-message preview.
- Added validation recovery for AI output that includes an end time without a start time: the incomplete time range is ignored and the task remains untimed.
