# Vibelton status · 23 December 2026

## Handoff

**Written 23 December 2026, 15:47 GMT.** Every claim here was true then and may have moved on. Check the branch, Live's session and the installed script before acting.

**Goal:** a local copilot for Ableton Live that Codex or Claude Code can use through MCP. Order agreed with Jim: safety fixes, read-only MCP, then MCP writes. The first two are done. Single undo is the last proof needed before asking about writes.

**State when written**

- Branch `fix/popout-button`, all work committed locally, nothing pushed, no pull request opened. 35 other working-tree entries are Jim's own.
- All four installed Remote Script files match the repo.
- Live was open on the disposable `Step1 Outcomes vibelton-working-copy.als`, session `3d1d791b-cc53-4d49-8ff2-edb431d9e4af`, started 15:46. The saved file is blank, so the test devices and edits from the morning are gone. Nothing has been sent to this session.
- No Vibelton server or watcher was running, and no MCP client is registered.

**Next step: the single-undo test.** Jim approved it in the disposable copy only.

1. Check that Live still has that Set and read its current session ID from `~/.vibelton/state.json`. Live pauses its heartbeat for several seconds after opening a Set.
2. Run these stages in order, with the same new output folder. Each stage runs once per folder.

   ```sh
   SET="$PWD/output/step1/Step1 Outcomes vibelton-working-copy Project/Step1 Outcomes vibelton-working-copy.als"
   python3 scripts/live_step1_probe.py --set "$SET" --session <id> --out output/step1/live5 device_names
   python3 scripts/live_step1_probe.py --set "$SET" --session <id> --out output/step1/live5 undo_arm
   python3 scripts/live_step1_probe.py --set "$SET" --session <id> --out output/step1/live5 undo_watch
   ```

3. Run `undo_watch` in the background, then ask Jim to click Live's main window, press Cmd+Z once and leave Live alone for 15 seconds. The morning's session had no permission to send keys to Live. The watcher gives up after about 1 hour 55 minutes, or if Live is closed. `undo.json` in the output folder allows a later comparison if nothing else changed.
4. Report exactly what one undo restored and what it did not. A pass covers only the action types tested, which are pan and a device parameter.
5. Add the evidence rows to `docs/step-1-live-evidence.jsonl`, then update the Live record and this file.

**If it passes:** stop and ask Jim separately before building any MCP write.

**If it fails:** the likely fix is grouping each job with `begin_undo_step` and `end_undo_step`. Both names are in Live's program file, but neither has been tried. Write the change and failing tests in the repo only. Show Jim the diff and get fresh approval before a backup and install, because the earlier install approvals are used up.

**Limits that still apply**

- No MCP writes, Remote Script install, spending, installs outside the repo or feature removal without Jim's approval.
- Write to Live only in the disposable copy. Jim chooses Don't Save when closing it.
- Keep both script backups until Jim says delete. The local chat histories still hold the clipboard text and have not been approved for deletion. Never print or commit that text.
- The [design](docs/phase-1-architecture.md), [setup guide](docs/mcp.md), [counterexamples](docs/step-1-counterexamples.md) and [Live record](docs/step-1-live.md) hold the detail.

**Suggested skills**

- `tdd` if the undo grouping has to be written.
- `diagnosing-bugs` if one undo restores something unexpected.
- `code-review` before asking Jim to approve a Remote Script change.
- `security-review` before any MCP write tool is offered, once Jim has approved building one.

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
- Deleted the first disposable Set and its project folder with Jim's approval. No project or state file checked still holds the clipboard text. Local chat histories do. See the [Live record](docs/step-1-live.md).
- Fixed theory spelling in `5c6f170`. 21 of 30 standard keys were wrong, and all 30 are now tested.
- MCP now names the controls of Ableton's own devices only (`5916bd5`). Rack, plug-in, Max for Live and unknown devices stay unnamed. The tests caught 8 of 8 deliberate leaks.
- Passed in [real Live](docs/step-1-live.md#browser-chat-original-set-and-a-real-mcp-client): original-Set refusal, chat through the page, and a real Claude Code session using all seven tools.
- Full suites before the last test-driver and document changes: 591 Python tests in the working tree, 560 in a clean export, 20 JavaScript. All pass.

## In progress

- **Single undo, first attempt did not pass.** On 23 December at 15:54 an Undo in the disposable Set restored both edits of the test job, but also reversed an earlier, separate job that should have survived. Everything else in the Set was unchanged. Either one Undo covers several jobs, or Undo was pressed twice within about a second. The first watcher kept only the final state, so it could not tell. Restaged at once with three earlier jobs and a log of every state, in `output/step1/live6`: all three gone means merged jobs, two left means a double press. Waiting for Cmd+Z.

## Blocked or awaiting a decision

- **Jim:** press Cmd+Z once when the test is staged.
- **Jim:** separate approval for MCP writes, after single undo passes. Not started.

## Handover notes

- `fix/popout-button` holds 35 working-tree entries that predate this work. Commit by explicit path. `vibelton/server.py` imports untracked `taste` and `als_corpus`, so do not commit it alone.
- Port 8765 belongs to another app. `.env.local` can hold an API key and overrides the environment, so chat may make a paid call even with an empty key set. Run a clean export to avoid it.
- Keep both script backups in `~/.vibelton/bridge-backups` (`20261222T154734Z`, `20261222T161213Z`) until Jim says delete.
- Noticed, not fixed: the dark minor progression i–VI–iv–V gives a minor v chord. CE-10 and CE-12 are open in the [counterexample log](docs/step-1-counterexamples.md).

## Decisions

- Jim chose hybrid MCP on 22 December. Keep deterministic local planning and optional API access. The read-only MCP server is built and tested with Claude Code, but not left registered with any client. No write tools exist.
- Assistants may see control names of Ableton's own devices, never rack macro or plug-in names. Jim's decision, 23 December.
- Distinguish a queued request, handler completion, verified readback and human listening. Existing evidence shows they can diverge.
- A permanently unreadable parameter needs inspection. Never infer successful restoration from a queue acknowledgement or a mix/device undo notice.
