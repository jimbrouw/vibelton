# Live 12.3.2 verification · 22 December 2026

**Stopped during fixture setup.** The updated bridge connected. No verification command was sent to Live. See [automated counterexamples](step-1-counterexamples.md) for the separate fake-host evidence.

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

## Outstanding Live evidence

| Check | Required observation | Result |
| --- | --- | --- |
| Failed duplication | Command-specific error, no completion, source still enabled and adjacent track unchanged | Not run |
| Device parameter rollback | Original, requested and observed values, inverse preview and restored value. Distinguish ordinary rollback from an actual failed write. | Not run |
| Unsupported insertion | Command-specific error with no completion or chain change | Not run |
| Arrangement and rollback | Preview and placement agree, rollback removes only the recorded additions and preserves the sources | Not run |
| Composition Lab | Revision and compile preview agree with clip, note and timing readback. Check existing instruments and metre separately. | Not run |

No native single-undo, audio quality or MCP execution claim follows from this run.
