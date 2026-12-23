# Vibelton status · 23 December 2026

## Handoff

**Updated 23 December 2026 on Jim's Mac mini**, on local branch `feat/mcp-writes`, started from `67544e6`. Nothing from this branch has been pushed. Check the branch, pull request and tests before relying on this.

**Goal:** a local copilot for Ableton Live that Codex or Claude Code can use through MCP. Order agreed with Jim: safety fixes, read-only MCP, then MCP writes.

**State when written**

- Jim approved building and testing MCP writes in the repo for track pan and named controls on Ableton's own devices only, each batch approved in Vibelton by hold-to-confirm.
- **Built and locally verified. Unproven in Live.** An assistant can file a request with `request_apply`. A card in Vibelton shows the real change, and a 1.5 second hold sends it once through the Production service.
- The three open undo gaps in [CE-13](docs/step-1-counterexamples.md#ce-13--one-undo-reversed-several-separate-jobs) are closed in the repo, in bridge `2026-12-23-undo-step-2`. **That script is not installed anywhere.** The bridge tested in Live is `2026-12-23-undo-step-1`.
- Until the new script is installed, every write is blocked with `single_undo_unavailable`, because the older one does not advertise `parameter_undo_v1`.
- Tests: 608 Python and 31 JavaScript, all passing, up from 566 and 19 at the start of this branch. These include one run through the real MCP process, app server and Remote Script code against a fake Song. The card was also checked in headless Chrome. A fresh review's findings are in [CE-14](docs/step-1-counterexamples.md#ce-14--faults-a-fresh-review-found-in-the-mcp-write-path).
- [Pull request 4](https://github.com/jimbrouw/vibelton/pull/4) from `fix/popout-button` into `main` was open, mergeable and unmerged at `67544e6`, with no automatic checks. Its description covers only the first four changes of its 50 commits.

**Next step: ask Jim.** Two approvals are needed, and neither has been given:

1. Install the new Remote Script, and where: the MacBook with its disposable Set, or the Mac mini.
2. Then run the Live test below.

**Live test, when approved.** In the disposable copy only:

- Request, short press, full hold, then check `verified` and one Undo, with an earlier job left intact.
- Undo with one of Jim's own edits just before a Vibelton job, and again just after it.
- A batch that changes nothing, then Undo.
- An automated control and a macro-driven one. Setting an automated control may override its automation. The bridge does not report this.

**Limits that still apply**

- No Remote Script install, push, merge, spending, installs outside the repo, feature removal or wider scope without Jim's approval. `request_rollback`, tempo and arrangement copies are out of scope.
- Write to Live only in the disposable copy. Jim chooses Don't Save when closing it.
- On the MacBook, keep all three script backups until Jim says delete. The local chat histories there still hold the clipboard text and have not been approved for deletion. Never print or commit that text.
- The [design](docs/phase-1-architecture.md), [setup guide](docs/mcp.md), [counterexamples](docs/step-1-counterexamples.md) and [Live record](docs/step-1-live.md) hold the detail.

**Which machine**

- Only on the MacBook: the installed script, its backups, the disposable Set, the `output/step1` evidence and Jim's 35 uncommitted files. The notes under Done and Handover describe that machine.
- On the Mac mini: Ableton Live 12 Suite is in Applications. No Vibelton script was found in Jim's Music folder, but Live was not opened and its User Library location was not checked. There is no `.env.local`.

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
- Closed the three CE-13 undo gaps (`1a20fb5`, failing tests in `e8e4542`) and built MCP writes for pan and named controls with hold-to-confirm. Repo only, unproven in Live.

## In progress

- Nothing.

## Blocked or awaiting a decision

- **Jim:** approval to install bridge `2026-12-23-undo-step-2`, and on which Mac to run the Live test.
- **Jim:** approval to push `feat/mcp-writes` or open a pull request.

## Handover notes

- `fix/popout-button` holds 35 working-tree entries that predate this work. Commit by explicit path. `vibelton/server.py` imports untracked `taste` and `als_corpus`, so do not commit it alone.
- Port 8765 belongs to another app. `.env.local` can hold an API key and overrides the environment, so chat may make a paid call even with an empty key set. Run a clean export to avoid it.
- Keep all three script backups in `~/.vibelton/bridge-backups` (`20261222T154734Z`, `20261222T161213Z`, `20261223T161201Z`) until Jim says delete.
- Noticed, not fixed: the dark minor progression i–VI–iv–V gives a minor v chord. CE-10 and CE-12 are open in the [counterexample log](docs/step-1-counterexamples.md).

## Decisions

- Jim chose hybrid MCP on 22 December. Keep deterministic local planning and optional API access. The read-only MCP tools were tested with Claude Code in real Live, but the server is not left registered with any client. The one write tool, `request_apply`, has only run in tests.
- Jim approved MCP writes for track pan and named controls on Ableton's own devices only, on 23 December. Each batch needs a hold in Vibelton.
- Assistants may see control names of Ableton's own devices, never rack macro or plug-in names. Jim's decision, 23 December.
- Distinguish a queued request, handler completion, verified readback and human listening. Existing evidence shows they can diverge.
- A permanently unreadable parameter needs inspection. Never infer successful restoration from a queue acknowledgement or a mix/device undo notice.
