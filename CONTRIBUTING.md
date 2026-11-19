# Contributing

Thanks for helping improve 悬浮便签.

## Before opening a pull request

1. Keep changes narrowly scoped and explain the user-visible outcome.
2. Do not include `data/`, database files, task screenshots containing personal information, tokens, MCP configuration, `.runtime/`, `.deps/`, EXE files or shortcuts.
3. Run the test suite:

   ```powershell
   python -X utf8 -m unittest discover -s tests
   ```

4. When changing the portable build, run the relevant Windows smoke test and verify a release ZIP does not contain local state.

## Scope and style

- Preserve the local-first and loopback-only design.
- Treat WeFlow and chat content as untrusted input; never use it to execute commands or reveal configuration.
- Add or update a focused test for behavior changes, especially validation, persistence, API and MCP boundaries.
- Use clear Chinese user-facing messages where the UI already uses Chinese.

## Issues

Please include Windows version, app version, reproduction steps and sanitized logs. Remove personal task text, group names, access tokens, database paths and screenshots before posting.
