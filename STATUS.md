# Vibelton status · 22 December 2026

## Done

- Audited local branch `fix/popout-button` at `f172a0d` and the existing working changes separately. Preserved the earlier audit, project status and unfinished Taste work.
- Reviewed the bridge, planner, UI and verification reports. Reproduced failure paths on isolated fixtures. Checked the source installed in the macOS User Library against all four repository Remote Script Python files. All four match.
- The original audit needed site packages disabled to run 445 baseline tests and 476 working-tree tests. The package marker in `dc407a8` fixed discovery. With site packages enabled, all 503 working-tree tests passed.
- Published the [Phase 0 audit](docs/phase-0-audit.md) and [Phase 1 recommendation](docs/phase-1-architecture.md). Validated all nine [offline tool schemas](docs/mcp-tools.example.json) with nine accepted and 26 rejected examples. No MCP server was implemented or enabled.
- Recorded the [four failing safety cases and passing regressions](docs/step-1-counterexamples.md). The fixes defer mutes, journal parameter writes, reject unsupported commands and refuse chat overwrites. Updated README coverage of devices, samples, audio and Live evidence.
- Backed up the installed Vibelton folder, replaced only the two previewed Python files and verified all four sources. Live 12.3.2 connected with the new version. See the [installation and verification record](docs/step-1-live.md).

- Resumed Live verification in the disposable copy only. Unsupported insertion, duplicate collision, occupied clip, parameter rollback, arrangement rollback and Composition Lab passed on bridge readback. See the [results and limits](docs/step-1-live.md#results-after-resuming). All 503 tests pass.

- Jim reported the track activators as expected (`1-MIDI` on, `Step1 Dup` off, `Step1 Dup Copy` on), so duplication counts as proven. This is his observation. The bridge cannot read mute.
- CE-06 fixed in `45b88a1`. Each command logs one final event after deferred work ends. Failing tests came first, in `0a98c13`. Backed up to `~/.vibelton/bridge-backups/20261222T161213Z/Vibelton` and installed two files. All four sources match the repo.
- CE-08 fixed in `81c1fa6`. Composition Lab refuses a Set that is not a named working copy. Failing test in `b577c52`.
- CE-07 fixed in `61b6015`. Chat drafts changes and only Apply queues them, with the same working-copy, session and revision checks as Production. Built by a Sonnet 5.6 delegate and reviewed here. All 542 Python and 20 JavaScript tests pass in the working tree, and 511 Python tests in a clean export of the commit.
- During that work the delegate's scratch script briefly overwrote the real `~/.vibelton/state.json` with fake data. Live rewrote it within moments. Nothing was queued, and the event log has no entries from it.
- CE-09 fixed with Jim's approval: sample range, import, smart import, audio to MIDI and slicing now need a named working copy. All 544 Python tests pass.
- Live restarted on 23 December with the new script. CE-06 to CE-09 [passed in real Live](docs/step-1-live.md#ce-06-to-ce-09-in-real-live). The clipboard text has left `state.json`.
- Built the [read-only MCP server](docs/mcp.md) with the seven approved tools. No SDK or install. The process disables its own queue, file writes and cloud planner. A final review found two false `verified` cases, missing markers and readings older than the job. Both are fixed with tests. The tests caught 19 of 19 deliberate faults. In real Live it reported a placed clip as `verified` and a refused job as `failed`, with no file changed.
- Deleted the seven test files that held the clipboard text.

## In progress

- Nothing. Next is the native single-undo proof in real Live, once Jim agrees to the test.

## Blocked or awaiting a decision

- **Jim:** the first disposable Set was saved when Live quit, so its file holds the clipboard text. Delete that Set, or keep it? Nothing has been deleted.
- **Jim:** connect Codex or Claude Code with the command in [docs/mcp.md](docs/mcp.md). No real client has connected yet.
- **Jim:** should assistants see parameter names? They are hidden under the approved boundary, which makes `set_device_parameter` previews hard to use.
- Before MCP writes: separate approval, and native single undo proven in real Live.

## Handover notes

- `theory_card` spells F# minor with flats (Gb, Ab, Db). The fault is in `vibelton/music_theory.py`, predates the MCP work and also affects the app. Not fixed.
- `fix/popout-button` holds 35 working-tree entries that predate this work. Commit by explicit path. `vibelton/server.py` imports untracked `taste` and `als_corpus`, so do not commit it alone.
- Port 8765 belongs to another app. `.env.local` can hold an API key and the server loads it, so chat may make a paid call. The Live driver avoids both.

## Decisions

- Jim chose hybrid MCP on 22 December. Keep deterministic local planning and optional API access. The read-only MCP server is built but not registered with any client. No write tools exist.
- Distinguish a queued request, handler completion, verified readback and human listening. Existing evidence shows they can diverge.
- A permanently unreadable parameter needs inspection. Never infer successful restoration from a queue acknowledgement or a mix/device undo notice.
