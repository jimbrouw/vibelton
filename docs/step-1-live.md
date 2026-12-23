# Live 12.3.2 verification · 22 December 2026

**Resumed and run in the disposable copy only.** Every check the bridge can read back passed. Track mute, metre markers and anything visible in Live are still open, because this run had no screen access. See [results](#results-after-resuming), the [raw evidence](step-1-live-evidence.jsonl) and the separate [fake-host counterexamples](step-1-counterexamples.md).

## Remote Script

Before overwriting either file, the installed folder was backed up to `~/.vibelton/bridge-backups/20261222T154734Z/Vibelton` outside the User Library. All nine files were checked against the original by SHA-256. Keep this backup until Jim requests removal. To roll back, restore that directory to `~/Music/Ableton/User Library/Remote Scripts/Vibelton` and restart Live.

The two-file change list was shown before copying. The installed Python sources then matched the repository at `58d4ea4` byte for byte. SHA-256 prefixes follow.

| Source | Before | After |
| --- | --- | --- |
| Vibelton.py | d7e405052d53 | 1ed1268d8b96 |
| composition_bridge.py | b443070c41d0 | 5853ac2fcd9b |
| audio_bridge.py | 892bde5bc4b5 | unchanged |
| `__init__.py` | 00137e88d733 | unchanged |

Live was closed when updated. Launching Suite 12.3.2 loaded `2026-12-22-chat-safety-1`. Port 8765 returned HTTP 404 from another service. A loopback server on 8766 reported `connected: true` and session `96f6952d-7c9a-48c4-9500-56e1eb71e242`. Advertised capabilities included `production_v1`, `composition_v1`, `arrangement_copy_v2`, `audio_import_v1`, `session_scene_v1` and `song_sketch_v1`.

## CE-05 · Unexpected track name

I saved a new, blank test Set as `Step1 1548 vibelton-working-copy.als` under the repository's ignored `output/step1` directory. It had two MIDI tracks, two audio tracks, eight scenes, no clips and a tempo of 120 BPM in 4/4. No existing project was opened.

The planned duplicate-name collision needed track 2 to be called `1-MIDI Copy`. During UI setup the rename field received unrelated clipboard text. Live's UI and the bridge agreed on the unexpected name. The saved file still held `2-MIDI` and no custom track names. All four tracks still had zero Session and Arrangement clips. The clipboard text is omitted.

I stopped without saving the rename, undoing it or retrying. The local queue contained zero commands since backup and only ready and debug events. No Production or Composition preview had run. The 17:00 UTC scheduled run was paused before its first execution. On resumption, avoid paste for track names and compare the label against the intended value in the UI and bridge before any command.

## Results after resuming

Jim approved resuming in the disposable copy with a verified label and no pasting. Session `96f6952d` was still open on the same Set. [The driver](../scripts/live_step1_probe.py) checked the exact Set path, session and heartbeat before each write, logged the expected result first, and stopped at the first mismatch. The bridge created every label and the exported state confirmed it. The keyboard and clipboard were not used. The track with the unexpected name was left alone.

Commands went through the bridge queue and the Production and Composition services. The server and chat planner were not run, so there was no cloud call. Plans, jobs and revisions went to `output/step1/live`.

| Check | Observed in Live 12.3.2 | Result |
| --- | --- | --- |
| Unsupported insertion | `set_tempo 133` then `add_device`. Error with the command ID, no completion, tempo still 120, no device added. | Pass |
| Failed duplication | Mute then duplicate `1-MIDI` with `1-MIDI Copy` already present. Error with the command ID, no completion, exported state identical. | Pass. Mute confirmed by eye |
| Successful duplication | Copy directly after its source, only the inherited clip replaced, source clip unchanged. | Pass. Mute confirmed by eye |
| Occupied clip | Chat-style write refused with the command ID, state identical. | Pass |
| Parameter write and rollback | Operator Volume 0.39999979734420776 to 0.25. Dry run listed one value. Rollback restored the original exactly. | Pass |
| Write Live will not hold | Algorithm held 5 when asked for 5. Asked for 5.4, readback disagreed, the job was `Failed` and the final value was 0, the original. The value in between is not recorded. | Pass, **restore inferred** |
| Partial batch | Volume to 0.25, then Device On to 0.4. `Partial failure`, one recorded change, Device On still 1. Rollback restored the exact state. | Pass |
| Arrangement and rollback | House scaffold previewed 56 copies from bar 17. The same 56 were read back. Rollback removed 56 of 56 and restored the exact state. Sources and an unrelated clip survived. | Pass |
| Composition Lab | One role, 4/4 then 7/8. Timing and metre matched the compile, and all 14 notes matched the saved score on pitch, start, duration, velocity and mute. Probability and velocity deviation were sent but not read back. Existing clips, devices and mixers were unchanged. A locked part refused an edit. | Pass, status `Applied` |

"Exact state" means everything the bridge exports, apart from the song-length flag that Production already excludes.

### Refused stale plan

The first arrangement attempt stopped with `Live project state changed` and wrote nothing. Live had filled in the routing label on two new tracks a moment after creating them, so the plan was out of date. The driver now waits for the state to settle. A client that creates tracks and plans at once will be refused the same way and needs a fresh snapshot.

### CE-06 · A failed job can still log completion

> Fixed in `45b88a1`, installed and [passed in real Live](#ce-06-to-ce-09-in-real-live). See [CE-06](step-1-counterexamples.md#ce-06--a-failed-job-can-still-log-completion). The text below describes the bridge that ran these checks.

Reproduced on fakes only. Several Production handlers (Session scenes, drum split, Session-to-Arrangement, Arrangement copies, locator probe and templates) report failure through a callback and return normally. The execution file then says `Failed` or `Partial failure`, and the command still logs `command_complete`. One handler was reproduced. The rest come from reading the code, as do the stock and VST instrument loaders, which log a load failure and then complete. The parameter and Composition paths raise and are not affected.

No code branches on that event, but the app's activity list shows it, so a failed job can appear there as “Executed 1 action(s)”. Read results from the execution file, as `job_status` does.

## CE-06 to CE-09 in real Live

23 December, Live 12.3.2, bridge `2026-12-22-command-outcome-1`. Every check passed with no mismatch. The [raw evidence](step-1-live-evidence.jsonl) holds these rows under the stages `unsaved`, `outcomes` and `chat`.

| Check | Result on readback |
|---|---|
| Unsaved Set | Chat, Composition Lab, sample import and the shared audio-to-MIDI and slicing write were refused. Nothing was queued. |
| Failed job | A copy onto an occupied beat gave `Failed`, one error, no completion and no change. |
| Deferred job | The cue probe ran for 0.8 seconds. One completion followed its finish and no cue was left. |
| Missing instrument, impossible MIDI route, empty copy | One final error each. The exported Set was unchanged. |
| Playback | Start and stop gave one completion each. |
| Chat | A draft queued nothing. Apply made exactly the two listed changes. A repeat, a stale draft and an unsupported action were refused. |

- Chat was checked through its review module, not the server or the browser page, to avoid a paid planner call.
- Refusing a saved original Set was not tried in this run. It [passed later](#browser-chat-original-set-and-a-real-mcp-client).
- MIDI routing retries still log several plain `error` events before the final one. Only the final one carries the command ID.

The earlier disposable Set was saved when Live quit on 23 December, so its file now holds the test tracks and the clipboard text. Live had kept the blank version in its Backup folder with the original checksum. These checks used a new copy of that backup, and its file is unchanged. The saved file also records the track activators as Jim reported them: `1-MIDI` on, `Step1 Dup` off, `Step1 Dup Copy` on.

Jim approved deleting that earlier Set. Its whole project folder was deleted on 23 December, after confirming that the blank version exists separately. 1,504 project and state files were then checked and none holds the text. The text does remain in local Claude, T3 and Codex chat histories, because it was a chat message. Those were not touched. Time Machine, media and archive files were not searched.

## Browser chat, original Set and a real MCP client

23 December, Live 12.3.2, same bridge. New rows in the [raw evidence](step-1-live-evidence.jsonl) use the stages `original`, `device_names` and `undo_arm`.

| Check | Result |
|---|---|
| Saved Set not named as a working copy | A disposable blank copy. Chat, Production, Composition Lab, sample import and the shared audio-to-MIDI and slicing write all refused. Nothing was queued. Live and the file were unchanged. |
| Control names on real devices | Shown for Operator, Wavetable and Drift. Hidden for a factory drum rack with named macros and for Apple's AUDelay plug-in. |
| Chat through the page | Preview queued nothing, and Apply stayed disabled until the box was ticked. Apply sent one command. Live then showed 126 BPM, one new track, one instrument and a 16-note clip in A minor. The eight existing tracks were unchanged. |
| Stale draft on the page | Refused with "Not sent. Live project state changed". Tempo unchanged. |
| Claude Code 2.1.355 | Connected with the command in the [guide](mcp.md) and called all seven tools. The test job came back `verified`. Nothing was queued. |

- The first `original` run stopped at its own connection check, before trying anything. Live pauses its heartbeat for several seconds after a Set opens. The repeat passed.
- The refusal lives in the Vibelton app. The Remote Script does not check the Set's name, so anything writing straight to the command queue bypasses it.
- Production rollback on an original Set still rests on tests.
- The page ran from a clean export with no `.env.local`, on its own port, with a test-only data folder. Jim's uncommitted Taste work was not part of it.
- For the Claude Code session, the guide's command had one addition, a test-only data folder, so no real job history was shown. The unmodified command was only checked for connecting. File and shell tools were off. The registration was removed afterwards.
- The raw tool results were searched for every name in the Set. No track, clip, device, Set, macro or plug-in name appeared, and no internal ID.

## Single undo: failed, then passed with the fix

23 December, bridge `2026-12-22-command-outcome-1`. Jim pressed Undo in the disposable Set. The driver read Live before and after and sent nothing in between.

| Attempt | Before Undo | After Undo |
|---|---|---|
| 15:54 | One earlier pan job, then one job with a pan and Operator Algorithm | All of it reversed |
| 16:08 | Three earlier pan jobs, then the same two-edit job | All four jobs reversed in one reading |

Both edits of the last job were restored exactly, but the earlier jobs should have survived. Nothing else the bridge exports changed. Two quick presses would have left two of the three earlier jobs, so the second attempt rules that out. The bridge exports about once a second. See [CE-13](step-1-counterexamples.md#ce-13--one-undo-reversed-several-separate-jobs).

With Jim's approval the fix was installed at 16:12 as bridge `2026-12-23-undo-step-1`. The installed folder was first backed up to `~/.vibelton/bridge-backups/20261223T161201Z/Vibelton` and checked. SHA-256 prefixes: `Vibelton.py` d842f6b59f33 to a3fbec220286, `composition_bridge.py` 181b53c0d484 to 8a6b955d2672. The other two files and all other control surface scripts were unchanged.

| Attempt | Before Undo | After one Undo |
|---|---|---|
| 16:15 | The same three earlier jobs and two-edit job | `2-MIDI` pan and Operator Algorithm back to their originals. All three earlier jobs kept. The exported Set equals the state just before the last job. |

## Still open

- **Mute.** Closed by observation. The bridge does not export mute, so Jim looked: `1-MIDI` on, `Step1 Dup` off, `Step1 Dup Copy` on, as expected. No tool can read this back.
- **Duplicate throwing or doing nothing inside Live.** Only the name collision was exercised. The other paths rest on fakes.
- **Restoring after a rejected write.** Live may have moved the value and been restored, or ignored the request. The evidence cannot tell these apart. Changed-then-restored and refused restores rest on fakes.
- **Fractional values on wide ranges.** Readback allows a difference of 0.000001 and Live appears to store 32-bit values, so a request like 77.7 on a 0–100 control would probably be rejected and restored. Not tested.
- **Metre markers and visible placement.** Both need Live's UI. Markers were not inserted, so Composition stays at `Applied`, not `Verified`.
- **Audio and listening.** Not tested.
- **Native single undo beyond pan and device parameters.** Tempo, clips, tracks, arrangement copies, Composition Lab and chat are not grouped. Volume and sends use the same path but were not tried. Edits made by hand next to a Vibelton job were not tested either.
