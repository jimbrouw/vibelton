# Vibelton status · 23 December 2026

## Handoff

**Written 23 December 2026, 16:40 GMT.** Every claim here was true then and may have moved on. Check the branch, pull request, Live's session and the installed script before acting.

**Goal:** a local copilot for Ableton Live that Codex or Claude Code can use through MCP. Order agreed with Jim: safety fixes, read-only MCP, then MCP writes. The first two are done.

**State when written**

- **Single undo passed in real Live** at 16:15 with bridge `2026-12-23-undo-step-1`, for one job with a pan and a device parameter. Three earlier jobs survived. Before the fix, one Undo reversed all four. See [CE-13](docs/step-1-counterexamples.md#ce-13--one-undo-reversed-several-separate-jobs).
- The fix is `27923cd`. All four installed files match the repo. Backup: `~/.vibelton/bridge-backups/20261223T161201Z/Vibelton`.
- Tests with the fix: 597 Python in the working tree, 566 Python and 19 JavaScript in a clean export. All pass.
- Branch `fix/popout-button` was pushed to `origin` with this commit, at Jim's request. The repo is public. [Pull request 4](https://github.com/jimbrouw/vibelton/pull/4) into `main` is open on this branch, so it now includes all of this work. Its description was not updated and it was not merged.
- 35 other working-tree entries are Jim's own. They were not committed or pushed.
- Live had the disposable Set open, with unsaved test devices. No Vibelton server or watcher was running, and no MCP client is registered.

**Next step: stop and ask Jim.** The agreed gates are met: single undo passed and a real client connected cleanly. MCP writes still need his separate approval, and nothing has been built. Tempo and arrangement copies are in the write design but have no proven single undo.

Proposed to Jim, not approved: pan and named controls on Ableton's own devices only, each batch approved in Vibelton with hold-to-confirm. Before release, close the three open undo items in CE-13 and test Undo with a hand edit beside a job. Installing the script stays a separate approval.

If Jim approves, start with failing tests in the repo. Send every write through the Production service, because the Remote Script does not check the Set's name. The [design](docs/phase-1-architecture.md) covers approval, expiry and read-back. If Jim has not answered, ask. Do not start.

**Limits that still apply**

- No MCP writes, Remote Script install, spending, installs outside the repo or feature removal without Jim's approval.
- Write to Live only in the disposable copy. Jim chooses Don't Save when closing it.
- Keep all three script backups until Jim says delete. The local chat histories still hold the clipboard text and have not been approved for deletion. Never print or commit that text.
- The [design](docs/phase-1-architecture.md), [setup guide](docs/mcp.md), [counterexamples](docs/step-1-counterexamples.md) and [Live record](docs/step-1-live.md) hold the detail.

**Suggested skills**

- `tdd` for the three open undo items in CE-13 and for any write tool.
- `diagnosing-bugs` if one undo restores something unexpected.
- `code-review` before asking Jim to approve any further Remote Script change.
- `security-review` before any MCP write tool is offered, once Jim has approved building one.
- `pr` if Jim wants pull request 4 described or split up.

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

- Nothing.

## Blocked or awaiting a decision

- **Jim:** separate approval for MCP writes, and for which actions. Not started.

## Handover notes

- `fix/popout-button` holds 35 working-tree entries that predate this work. Commit by explicit path. `vibelton/server.py` imports untracked `taste` and `als_corpus`, so do not commit it alone.
- Port 8765 belongs to another app. `.env.local` can hold an API key and overrides the environment, so chat may make a paid call even with an empty key set. Run a clean export to avoid it.
- Keep all three script backups in `~/.vibelton/bridge-backups` (`20261222T154734Z`, `20261222T161213Z`, `20261223T161201Z`) until Jim says delete.
- Noticed, not fixed: the dark minor progression i–VI–iv–V gives a minor v chord. CE-10 and CE-12 are open in the [counterexample log](docs/step-1-counterexamples.md).

## Decisions

- Jim chose hybrid MCP on 22 December. Keep deterministic local planning and optional API access. The read-only MCP server is built and tested with Claude Code, but not left registered with any client. No write tools exist.
- Assistants may see control names of Ableton's own devices, never rack macro or plug-in names. Jim's decision, 23 December.
- Distinguish a queued request, handler completion, verified readback and human listening. Existing evidence shows they can diverge.
- A permanently unreadable parameter needs inspection. Never infer successful restoration from a queue acknowledgement or a mix/device undo notice.
