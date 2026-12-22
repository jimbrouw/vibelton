# Vibelton status · 22 December 2026

## Done

- Audited local branch `fix/popout-button` at `f172a0d` and the existing working changes separately. Preserved the earlier audit, project status and unfinished Taste work.
- Reviewed the bridge, planner, UI and verification reports. Reproduced failure paths on isolated fixtures. Checked the source installed in the macOS User Library against all four repository Remote Script Python files. All four match.
- The original audit needed site packages disabled to run 445 baseline tests and 476 working-tree tests. The package marker in `dc407a8` fixed discovery. With site packages enabled, all 503 working-tree tests passed.
- Published the [Phase 0 audit](docs/phase-0-audit.md) and [Phase 1 recommendation](docs/phase-1-architecture.md). Validated all nine [offline tool schemas](docs/mcp-tools.example.json) with nine accepted and 26 rejected examples. No MCP server was implemented or enabled.
- Recorded the [four failing safety cases and passing regressions](docs/step-1-counterexamples.md). The fixes defer mutes, journal parameter writes, reject unsupported commands and refuse chat overwrites. Updated README coverage of devices, samples, audio and Live evidence.
- Backed up the installed Vibelton folder, replaced only the two previewed Python files and verified all four sources. Live 12.3.2 connected with the new version. See the [installation and verification record](docs/step-1-live.md).

- Resumed Live verification in the disposable copy only. Unsupported insertion, duplicate collision, occupied clip, parameter rollback, arrangement rollback and Composition Lab passed on bridge readback. See the [results and limits](docs/step-1-live.md#results-after-resuming). All 503 tests pass.

## In progress

- Nothing is running. The open Live session holds unsaved test tracks.

## Blocked or awaiting a decision

- **Jim, in Live:** confirm the track activators. `1-MIDI` on, `Step1 Dup` off, `Step1 Dup Copy` on. The bridge does not export mute. Then close the Set without saving.
- **Jim, decision:** CE-06. A failed arrangement job can still log `command_complete`, and the app's activity list shows it. Fixing it needs another Remote Script install and Live check. It must be fixed before MCP relies on events.
- Before MCP writes: chat still queues without review, and Composition apply does not check the Set's filename.
- Next after Step 1 review: read-only MCP. MCP writes need separate approval and real-Live proof of native single undo.
- The 17:00 UTC scheduled retry stays paused. It is no longer needed.
- Keep the script backup at `~/.vibelton/bridge-backups/20261222T154734Z/Vibelton` until Jim says delete.

## Handover notes

- `fix/popout-button` holds 35 working-tree entries that predate this work. Commit by explicit path. `vibelton/server.py` imports untracked `taste` and `als_corpus`, so do not commit it alone.
- Port 8765 belongs to another app. `.env.local` can hold an API key and the server loads it, so chat may make a paid call. The Live driver avoids both.

## Decisions

- Jim chose hybrid MCP on 22 December. Keep deterministic local planning and optional API access. No MCP server or write tools are enabled.
- Distinguish a queued request, handler completion, verified readback and human listening. Existing evidence shows they can diverge.
- A permanently unreadable parameter needs inspection. Never infer successful restoration from a queue acknowledgement or a mix/device undo notice.
