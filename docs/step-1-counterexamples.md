# Step 1 counterexamples · 22 December 2026

These results use in-memory Live objects and isolated queues. The [Live run](step-1-live.md) records the installation and setup checks separately.

## CE-01 · Failed duplicate muted the source

**Red** — In `3e565b9`, a thrown duplicate left Bass muted and emitted completion. A no-op also renamed its neighbour Keys to Bass Copy. See [exception and no-op tests](../tests/test_chat_bridge_safety.py#L162).

**Green** — `193aebb` requires an unambiguous source, an unused copy name, a new identity in the expected position and the expected track count. The bridge defers mutes until the other actions succeed, even when mute appears first in the batch. The tests check the original mute state, neighbouring track, clip and command events. A later failed note write can leave the new duplicate behind.

## CE-02 · A changed parameter disappeared from rollback

**Red** — The original value was 0.1. A request for 0.82 left 0.8. Both a readback mismatch and a setter throwing after the write could yield `Failed` with no usable inverse. The [bridge tests](../tests/test_production_bridge.py#L580) and [service rollback test](../tests/test_production.py#L130) failed in `3e565b9`. Separately, the [missing original test](../tests/test_production.py#L119) failed in `121a140` because a hidden parameter could queue without an original value.

**Green** — `58d4ea4` rejects missing originals, journals attempted writes and tries to restore on error. Tests check restoration to 0.1, preservation of earlier changes and a refused restore recorded as `Partial failure`. In the latter case the dry run returned one inverse. Executing it restored 0.1 and omitted the unattempted pan edit. A transient read error is checked again. If Live keeps refusing readback, the attempt stays flagged for inspection. A missing post-revision blocks automatic rollback.

## CE-03 · Unsupported insertion reported completion

**Red** — In `3e565b9`, `add_device` emitted `unsupported` followed by `command_complete`. The [command event test](../tests/test_chat_bridge_safety.py#L226) found no error tied to that command ID.

**Green** — `193aebb` checks all action types before dispatch. The tests require an error with the command ID, no completion and no earlier write in a batch containing an unsupported action. Device insertion remains unsupported.

## CE-04 · Chat deleted an occupied clip

**Red** — In `3e565b9`, the [occupied-slot tests](../tests/test_chat_bridge_safety.py#L248) recorded `delete` and `create` where the expected operation list was empty. A second track with the same name did not protect the clip.

**Green** — `193aebb` refuses the overwrite. Tests check clip identity, name, length and notes. An empty slot is writable. Finisher can replace the exact inherited clip on a verified fresh duplicate once, within that command. The permission cannot be reused for a later write.

## CE-06 · A failed job can still log completion

**Fixed, and passed in [real Live](step-1-live.md#ce-06-to-ce-09-in-real-live).** A Production handler that reported failure through its callback returned normally, so the command logged `command_complete` while the execution file said `Failed`. The cause was wider than first recorded:

- 11 callback-style job kinds could fail and still complete.
- Instrument loading, MIDI routing, playhead moves, playback and an empty Arrangement copy logged a problem and then completed.
- Work spread over several Live ticks logged completion before it finished.

Each command now logs one final event, `command_complete` or `error`, after its last deferred step reports. A pending mute runs only if everything succeeded.

- Test: [`tests/test_command_outcome.py`](../tests/test_command_outcome.py) in `0a98c13`. Before the fix, 11 tests gave 41 failures, with three controls passing. After it, all 11 pass.
- Fix: `45b88a1`, in `Vibelton.py` and `composition_bridge.py`.

## CE-07 · Chat queued changes without review

**Fixed, and passed in [real Live](step-1-live.md#ce-06-to-ce-09-in-real-live).** `/api/chat` sent the planner's actions straight to the command queue. It asked for no review or confirmation and did not check which Set was open.

A chat message now returns a draft. Apply queues that stored draft once, and only if all of these hold:

- The user confirmed a working copy, and the open Set's name shows it is one.
- Live is on the same session and revision as when the draft was made.
- Every action is on the chat list. One unsupported or unreadable action blocks the whole draft.

If the queue write fails, the draft becomes uncertain and cannot be resent. Drafts are lost when the server restarts.

- Tests: [`tests/test_chat_review.py`](../tests/test_chat_review.py) and [`tests/chat_review_card.test.cjs`](../tests/chat_review_card.test.cjs). Against the previous server, 21 of the 27 Python tests fail. All 27 pass now, as do the five card tests.
- Fix: `61b6015`.
- Limits: chat changes still have no recorded rollback. The page itself was checked against real Live on 23 December. See the [record](step-1-live.md#browser-chat-original-set-and-a-real-mcp-client).

## CE-08 · Composition Lab trusted a checkbox

**Fixed. Refusal of an unsaved Set and of a saved Set not named as a working copy passed in [real Live](step-1-live.md#browser-chat-original-set-and-a-real-mcp-client).** Composition Lab's apply needed the working-copy confirmation but never checked the open Set. A ticked box allowed writes to an original or unsaved Set. It now uses the same name check as arrangement, before it creates a job.

- Test: `test_apply_refuses_any_set_that_is_not_a_saved_working_copy` in [`tests/test_composition.py`](../tests/test_composition.py), commit `b577c52`. It gave nine failures before the fix and passes now.
- Fix: `81c1fa6`.

## CE-09 · Sample tools trusted a checkbox

**Fixed. Refusal of an unsaved Set and of a saved Set not named as a working copy passed in [real Live](step-1-live.md#browser-chat-original-set-and-a-real-mcp-client) for sample import and the shared audio-to-MIDI and slicing write. Range reservation and smart import rest on tests.** Range reservation, sample import, smart import, audio to MIDI and transient slicing had the same weakness as CE-08. All five now check the Set's name. Analysis that writes nothing still works on any Set.

- Test: `test_every_write_refuses_a_set_that_is_not_a_saved_working_copy` in [`tests/test_samples.py`](../tests/test_samples.py). It gave 14 failures across 20 cases before the fix and passes now.

## CE-10 · The chat reply can miscount its own list

**Open, cosmetic.** On the real page, "Set tempo to 126 bpm and create a deep house bassline in A minor for 4 bars" replied "Drafted 3 action(s)" above a list of four changes. The list, the queued command and Live all agreed on four. The reply text is written before the tempo change is added.

## CE-11 · Theory spelled keys with the wrong letters

**Fixed.** F# minor was shown with Gb, Ab and Db. 21 of the 30 standard keys had at least one wrong name. Each scale now uses one letter per note.

- Test: [`tests/test_music_theory.py`](../tests/test_music_theory.py) covers all 30 major and minor keys, sharp and flat, plus enharmonic roots, modes and chords. It gave 24 failures before the fix, in `de7b608`.
- Fix: `5c6f170`.

## CE-12 · An empty API key does not stop a paid chat call

**Open.** The app loads `.env.local` over the environment, so starting it with `OPENAI_API_KEY=` still uses the key in that file. The browser check avoided this by running an export of the repository without `.env.local`.

## CE-13 · One Undo reversed several separate jobs

**Fixed. The first fix [passed in real Live](step-1-live.md#single-undo-failed-then-passed-with-the-fix) for pan and a device parameter. Three follow-up gaps are closed in the repo only: not installed and not tried in Live.** In Live 12.3.2 four Production jobs ran one after another, seconds apart. One Undo reversed all four. An earlier attempt with two jobs did the same. Live merges a script's mixer and parameter writes into one undo step unless the script opens a step for each job.

The risk is that undoing the last job also removes earlier work. Whether edits made by hand can be merged in the same way was not tested. Vibelton's own rollback restores recorded values and is not affected.

- Test: `test_each_parameter_job_is_its_own_undo_step` and five more in [`tests/test_production_bridge.py`](../tests/test_production_bridge.py), commit `8570a60`. Four of the six failed before the fix. The other two guard limits that already held.
- Fix: `27923cd`. Each mixer or parameter job opens one step and always closes it. The execution file records `undo_grouped`.
- Limits: arrangement, Session, drum split, sample, Composition Lab and chat changes are not grouped. Most of them finish over several ticks, and a step left open would also swallow the user's own edits.

### The three follow-up gaps

Bridge `2026-12-23-undo-step-2`. The tests came first: nine of the undo tests failed before the fix.

| Gap | Before | Now |
| --- | --- | --- |
| The step cannot open | `Failed`, nothing written, but `undo_grouped: true` | `undo_grouped` is `false` until a step has really opened. |
| The step cannot be closed | `Applied` with `undo_grouped: false`, and Live might keep merging later edits | The bridge tries twice. If both fail the job is `Partial failure` with `undo_step_open: true`, and its values stay recorded for rollback. No Production job writes until the old step closes. The bridge retries at each state export, about once a second. |
| The job changes nothing | An empty step was opened, so Undo might reverse the job before it | The step opens at the first value that differs from Live. A job with nothing to change opens none and reports `no_change: true`. |

- The bridge advertises `parameter_undo_v1` only while it can give a job its own step.
- A value counts as already in place only if Live would hold exactly the same 32-bit number, so a small drift is still restored.
- Limit: while a step is stuck, recorded rollback is refused too. Undo in Live still works, but may reverse more than the job.
- Limit: nobody has seen real Live refuse to open or close a step. These cases rest on fakes.
- **Not tested:** Undo with an edit made by hand next to a Vibelton job. That needs real Live.
- Limit: if `begin_undo_step` opens a step and then raises, nothing closes it. Live has not been seen to do this, and closing a step that never opened might itself fail.

## CE-14 · Faults a fresh review found in the MCP write path

**Fixed in the repo. Not tried in real Live.** A reviewer who had not written the code found no way for a request to reach Live without a full hold, out of scope or twice. These faults were real, and each has a test that failed first:

| Fault | Now |
| --- | --- |
| One damaged request or decision file hid every approval card, or stopped the assistant filing anything new | Damaged requests are skipped. A damaged decision counts as already decided, because the batch may have been sent. |
| A batch that was fully applied, but whose undo step would not close, was called “only partly applied” | The card says all the changes were made and that Undo may reverse more. `job_status` still says `partial` and gives both counts. |
| A job stopped before its first real change was `Partial failure` if an earlier value was already in place | The job is `Failed`, because nothing changed. |
| The card still offered one Undo after Live had changed | The advice is withdrawn when the exported Set changes. An edit the bridge does not export, such as mute, is not noticed. |
| A very small change could read “from centre to centre” | Values are shown in full when rounding would hide the change. |

- Tests: [`tests/test_mcp_writes.py`](../tests/test_mcp_writes.py), [`tests/mcp_approvals.test.cjs`](../tests/mcp_approvals.test.cjs) and [`tests/test_mcp_end_to_end.py`](../tests/test_mcp_end_to_end.py). They catch 28 of 28 deliberate faults.
- Accepted: a stale request can be approved again if the edit that made it stale is undone within five minutes. The values are then the ones shown.

## Reproduction and totals

The first command ran 11 tests at `3e565b9` with 23 failing subtests across eight methods. Three controls passed. The additional missing-original case failed with `ValueError not raised` at `121a140`. At `58d4ea4` the first two commands cover 23 passing tests including the new cases.

```sh
python3 -m unittest -v \
  tests.test_chat_bridge_safety \
  tests.test_production_bridge.ProductionBridgeTests.test_failed_write_is_restored_and_prior_batch_action_is_recorded \
  tests.test_production_bridge.ProductionBridgeTests.test_failed_restoration_records_residual_change_for_rollback \
  tests.test_production.ProductionServiceTests.test_partial_parameter_rollback_restores_only_the_changed_target

python3 -m unittest -v \
  tests.test_production.ProductionServiceTests.test_parameter_write_with_no_original_value_cannot_queue \
  tests.test_production_bridge.ProductionBridgeTests.test_transient_restore_readback_failure_records_residual_for_rollback

python3 -m unittest discover -s tests
```

Before `dc407a8`, an installed package named `tests` shadowed local fixtures. Adding [the package marker](../tests/__init__.py) resolved three import errors. Normal discovery with site packages enabled and an isolated home passed 503 tests in the working tree, including the existing local Taste work. Counts can differ in a clean checkout.
