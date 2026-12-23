# Connect Codex or Claude Code to Vibelton

Vibelton includes a small read-only MCP server. Your coding assistant can use it to check Live, look up theory, draft plans and preview changes. **It cannot change your Set.** There are no apply or rollback tools.

## Connect

Run one of these yourself, with the path to your copy of Vibelton. The server needs Python 3 and nothing else.

```sh
claude mcp add vibelton -- python3 "/path/to/vibelton/scripts/vibelton_mcp.py"
codex mcp add vibelton -- python3 "/path/to/vibelton/scripts/vibelton_mcp.py"
```

Your assistant starts and stops the server. Keep Live open with the Vibelton control surface on. The Vibelton app does not need to be running.

## Tools

| Tool | What it does |
| --- | --- |
| `live_status` | Checks the connection and lists tracks, devices and parameter values under temporary IDs. |
| `theory_card` | Shows the notes, chords and a suggested progression for a key. |
| `plan_local` | Drafts steps from a short brief using Vibelton's local rules. |
| `composition_compile` | Calculates timing and locks for a saved Composition Lab revision. |
| `preview_batch` | Checks up to 16 proposed changes against current values. |
| `job_status` | Compares what a job asked for with what Live shows now. |
| `preview_rollback` | Shows what undoing a Production job would restore, remove or skip. |

## What your assistant's provider can see

The server runs on your computer and makes no network requests. Your assistant may send tool results to its AI provider under your plan.

Results contain temporary IDs, numbers, fixed words, Vibelton job IDs and the control names of Ableton's own devices, such as Filter Freq. Those names are the same for every Live user.

They never contain audio, files, notes, paths, or the names of your Set, tracks, clips, sections or devices. The controls of racks, plug-ins, Max for Live devices and any device this version does not recognise are listed without names, marked `names_shown: false`. A track's likely role, such as Bass, is guessed from its name on your computer. Only the role is sent.

This covers the Vibelton tools only. Your assistant may have its own access to files and commands.

## How far to trust a result

`job_status` compares the job with the bridge's latest reading of Live, which normally updates about once a second. It only counts a reading taken after the job finished, and it reports how old that reading is.

| Result | Meaning |
| --- | --- |
| `verified` | The latest reading shows every requested value, clip and marker. |
| `differs_from_live_now` | The job was applied, but Live now shows something else. It may have been edited or undone. |
| `applied_but_not_verified_now` | The bridge reported success, but this could not be checked now. |
| `partial`, `failed`, `interrupted`, `queued`, `unknown` | The job is unfinished, or its outcome is not a clean success. |

- `not_checked_because` says why a check was not possible. Straight after a job it is usually `no_reading_since_job`, so ask again in a second or two.
- Some markers are planned but never created, because Live could not read them back. These are counted as `deferred`.
- Jobs from an earlier Live session cannot be checked, because track IDs change when Live restarts.
- Composition Lab jobs are never `verified`. The server checks clip position and length, not the notes in them.
- The server cannot check mute, metre markers, sound or anything only visible in Live.

## Not proven yet

- Claude Code 2.1.355 connected on 23 December 2026 and used all seven tools on a disposable Set, with protocol 2026-07-28. Codex has not been tried. The older handshake was tested with scripted clients only.
- Control names can reveal which Ableton device is on a track. In that session Claude recognised Operator, Wavetable and Drift, although device names are never sent.
- Only the first 16 controls of a device are listed, and the result does not say when there are more.
- The list of Ableton's own devices was taken from Live 12.3.2. A device added in a later version stays unnamed until it is added to the list.
- One native Undo for a whole job is proven in Live for pan and a device parameter only. Tempo and arrangement copies are not grouped or tested, so `preview_batch` still reports `single_undo_unverified`.
