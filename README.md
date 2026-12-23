# Vibelton

A local natural-language copilot for Ableton Live 12.

**Composition Lab** is the **Compose MIDI** tab for original MIDI compositions with changing metres, locked parts, local revisions, and preserved user instruments. See [the workflow and local API](COMPOSITION_LAB.md) and [real Ableton verification](COMPOSITION_LAB_SMOKE_TEST.md).

## Main components

- `vibelton/server.py`: local chat app and action planner.
- `ableton_remote_script/Vibelton`: Ableton Control Surface script that runs inside Live and executes queued actions.
- `vibelton/music_theory.py`: reusable music theory brain for scales, relative keys, diatonic chords, rhythm feels, voice roles, and vibe-based progression recipes.

`Vibelton` is the canonical Remote Script for V2.1 work. The old `AbletonCopilotArranger` script has been moved to `legacy/` because it does not contain the current Finisher duplicate/mute actions.

The Python app includes **Finish & Produce**, **Compose MIDI**, **Prompt Library** and **Song Builder**. The Next.js home is a separate stub. The local file queue connects the server to the Live Remote Script. Supported actions include tempo, transport, tracks, scenes, generated MIDI, routing and mixing, selected clip copies, and Finisher operations. Chat only proposes changes: review them, confirm a saved working copy, then press **Apply to Ableton Live**. Chat changes have no recorded Vibelton rollback. The bridge refuses to overwrite an existing MIDI clip. Finisher can replace an inherited clip only on the new duplicate it just verified. A failed duplication leaves the original track’s mute state unchanged. A later failure can leave a new duplicate behind. Production and Composition Lab have separate review and confirmation flows.

The bridge can read and edit indexed parameters among at most 16 exposed parameters on each top-level device, with readback and inverse snapshots. When a write throws or readback disagrees, the bridge tries to restore the original. A partial result requires checking the recorded changes before rollback. Generic device/effect insertion remains unsupported. Stock instrument and VST browser loaders are candidate-based and do not yet verify the resulting chain. Automation, reliable by-name control, and patch recreation are not established.

The sample catalogue searches approved local folders on request. Recommendations rank a bounded candidate set using role, spectral fit, pitch and filename BPM hints. The catalogue does not measure tempo independently. Local audio analysis covers file and render inspection, band energy, stereo correlation, tuning, clashes, transcription and slicing. Render loudness and true peak are approximate mono-signal measurements. No persistent feel index, Splice control, continuous session capture or listening verdict is established.

## Quick Start

Check the installed Remote Script version first. The basic installer replaces the existing Vibelton folder, so back up local edits before installing. The combined [macOS installer](scripts/install_all.py) defaults to a dry run. A full graphical installation and update workflow and Windows parity remain unverified.

1. Install the Remote Script into your Ableton User Library:

   ```bash
   python3 install_remote_script.py
   ```

2. Open Ableton Live 12.
3. Go to `Settings -> Link, Tempo & MIDI`.
4. Choose `Vibelton` in a Control Surface slot.
5. Start the local chat app:

   ```bash
   python3 -m vibelton.server
   ```

6. Open `http://127.0.0.1:8765`.

## Arrange a selected map in Live

In **Finish & Produce → Arrange**, choose a style and one of its three bar maps. Select the existing Arrangement clips and the roles they should play, then review the exact section placements and any unfilled bars. Vibelton copies those clips into a new range after the current Arrangement; it does not replace the original material or generate new notes. Save and open a named working copy of the Set (include `vibelton-working-copy` in its name by default) before pressing **Apply to Ableton Live**. Check the job result before treating the placement as complete. **Undo Recorded Changes** deletes only the copies the bridge reports creating.

Choose **Build in → Session View scenes** when the material lives in Session View. The source picker lists every Live track, including tracks with no Session clips. Assign a role and a source clip, then review a seven-scene plan. Apply appends new named scenes and duplicates the selected clips into their matching section roles; the original scenes and clips stay in place. Rollback deletes the recorded new scenes if they have not been changed. The bar counts are scene labels and arrangement guidance: Live continues looping the clips until you launch another scene. Session scene execution requires the `session_scene_v1` bridge capability and a Live restart after installing this Remote Script update.

The Arrangement timeline path requires the `arrangement_copy_v2` Live bridge capability. After updating the Remote Script, restart Ableton Live and draft a fresh map for the new session. Section cues remain plan metadata unless the session passes the Live locator probe. See the [Arranger smoke results](ARRANGER_SMOKE_TEST.md#7-observed-results-2026-10-18-live-1232) for tested limits. Whole-bar Arrangement source clips of up to 16 bars are supported; clips with extended loop regions are not currently Arrangement copy sources. Unfilled roles and bars are shown in the plan for musical review.

## Optional ChatGPT Planning

Without a key, the deterministic local planner handles common commands at no model cost. With a key, selected prompts can incur API charges. The cloud planner sends the prompt text and system and genre context to OpenAI. It does not attach audio or Set files. Keep sensitive details out of prompts. Arrangement requests stay local, and provider errors trigger a local interpretation.

To enable optional API planning, set your key before starting the server.

```bash
export OPENAI_API_KEY="your_key_here"
```

On Windows PowerShell:

```powershell
$env:OPENAI_API_KEY="your_key_here"
```

## Music Theory Brain

Vibelton now has a deterministic backend theory layer that can be used by the planner, mentor features, and future UI panels.

It covers:

- major/minor scale notes
- relative major/minor shortcuts
- circle of fifths sharp/flat order
- diatonic chord maps
- chord qualities from intervals
- bass, tenor, alto, and soprano producer roles
- downbeat, upbeat, and syncopated rhythm feels
- vibe-based progression recipes

The local `POST /api/theory` endpoint requires the session token in the `X-Vibelton-Token` header. The web app supplies it automatically. For a local Python example from the repository root, run the following with the server on port 8765.

```bash
python3 - <<'PY'
import json
from urllib.request import Request, urlopen
from vibelton.security import TOKEN_HEADER, token_path

body = {"root": "A", "mode": "minor", "message": "sentimental romantic progression"}
request = Request("http://127.0.0.1:8765/api/theory", data=json.dumps(body).encode(),
                  headers={"Content-Type": "application/json", TOKEN_HEADER: token_path().read_text().strip()})
with urlopen(request, timeout=5) as response:
    print(json.load(response)["theory"])
PY
```

With an API key configured, chat can send theory questions to OpenAI. The dedicated theory endpoint always runs locally. Try these prompts in chat.

```text
Explain the music theory brain for C major and circle of fifths.
Make a sentimental romantic chord progression generator in A minor.
```

## Example Prompts

- `Set tempo to 124 BPM and create a 4 bar Am F C G chord progression.`
- `Add a bassline in A minor for 8 bars.`
- `Create drums and start playback.`
- `Make a track called Soft Keys and add a C major melody.`
- `Set Soft Keys volume to -8 dB and pan it left 20.`
- `Create an expanded 125 BPM house song sketch with genre-aware Ableton instruments and copy it to Arrangement View.`
- `Humanize the drums and add ghost notes.`

## V2.1 Smoke Test

Run the five prompts in `SMOKE_TEST.md` after each stage branch. Record Ableton-specific results in `LISTENING_NOTES.md`.

## Demo Set

The curated V2.1 demo prompts live in `demos/README.md`. Ableton sets and 30-second renders are pending.

## Device Chains

Stage 1.5 sound-chain targets live in `device_chains.json`. The current entries are manual-load placeholders until `.adv` files are created and tested in Ableton Live.

Focused Finisher checks live in `FINISHER_SMOKE_TEST.md`.

## Local Tests

Run:

```bash
python3 -m unittest discover -s tests
```

Tests cover planning, theory, local APIs, samples, analysis, Composition Lab, Production, rollback and bridge failures on fake Live objects. Real Live evidence is recorded separately in the smoke reports.

## Codex and Claude Code

An optional [MCP server](docs/mcp.md) lets either assistant check Live, preview changes and read job results. It can ask to change track pan and named controls on Ableton's own devices, and you approve each batch in Vibelton by holding a button. Asking for changes has not been tried in real Live.

## Known Limits

- Mix and device undo notices can appear before Live confirms rollback. Check the actual job and the values in Live.
- Stock-instrument loading depends on Ableton's browser search API and local library contents. One real-Live check loaded Operator on the intended track only. Other instruments are unverified.
- Each command logs one final event: `command_complete` or `error`. Checked in real Live on 23 December. `command_complete` means the bridge finished, not that the result was verified. Use the job status and check Live.
- Unsupported device insertion fails the command before dispatch. The bridge reports an error with the command ID.
- Arrangement copy requires `duplicate_clip_to_arrangement` on the target track. See the dated results below.
- [Unverified] Listening-panel results have not been collected yet.
- [Unverified] Demo `.als` files and audio renders have not been created yet.

## Queue Files

The server and Ableton bridge communicate through:

```text
~/.vibelton/commands.jsonl
~/.vibelton/events.jsonl
~/.vibelton/state.json
```

This keeps the first bridge dependency-free inside Ableton's Python runtime.

## V2 production desk

The Finish & Produce tab offers six selectable arrangement styles including House, Drum & Bass, Techno, UK Garage, Hip Hop, and Disco / Nu-disco. Each has three deterministic, read-only bar maps and a matching Finish Track structural diagnosis. Tempo can suggest a style when the range is distinctive; overlapping ranges are shown as possibilities because BPM does not identify a genre. The user always chooses the style and map.

These maps reuse existing material as planning references. They do not generate notes. The Live execution paths include selected Arrangement clip copies and Session scene creation. The Arrangement path supports more than the House Club map. An October 18, 2026 Live 12.3.2 smoke run recorded a 13-copy scaffold, seven section locators, full rollback and section rollback on a named working copy. Those results apply to the tested Set and bridge. Locator support is probe-dependent, and existing user cues, fades and warped edits are not generally proven.
