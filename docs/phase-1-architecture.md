# Architecture decision for Jim · 22 December 2026

**Recommendation — add an optional local MCP adapter, keep the deterministic app as the default, and retain direct API planning as an explicit option.** Start with inspection and proposals. The [audit](phase-0-audit.md) found failures in applying and recovering changes that rule out exposing the raw queue. **Jim chose this option (B, hybrid MCP) on 22 December.** The seven read-only tools were [built on 23 December](mcp.md). `request_apply` was built in the repo the same day for pan and named controls on Ableton's own devices, and is unproven in Live. `request_rollback` does not exist.

## What changes for a producer

| Path | Cost and access | Latency and responsibility |
|---|---|---|
| A. Keep today's local app and optional API only | Common commands need no account. Direct model requests use the user's separately metered API key. | Local rules avoid a network round trip. A focused cloud request currently has a 45-second HTTP timeout. Vibelton owns prompts, routing, validation and recovery. |
| B. Add MCP alongside A **(recommended)** | Eligible subscribers can use Codex or Claude Code within their plan limits without giving Vibelton a key. Local operation remains available when offline or out of quota. | The client interprets ambiguous briefs, asks questions and selects tools. Multiple client turns can add delay. Batch proposals keep individual notes and polling local. Vibelton supports two client paths sharing one execution policy. |
| C. Make MCP the primary cloud interface | Same subscription constraints. Keep offline planning and the existing optional API for compatibility. New cloud features would require a supported client first. | More orchestration and onboarding depend on the client. A producer staying in the app would have a less complete experience. |

These are design trade-offs. No latency benchmark or paid call was run. [OpenAI authentication](https://developers.openai.com/codex/auth/) separates ChatGPT sign-in from metered API access. [Codex MCP](https://learn.chatgpt.com/docs/extend/mcp) and [Claude Code MCP](https://code.claude.com/docs/en/mcp) support local stdio servers. [Claude subscription guidance](https://support.claude.com/en/articles/11145838-using-claude-code-with-your-pro-or-max-plan) warns that a configured API key can take precedence. MCP connects tools. It does not convert a subscription into an API credential for the app.

## Proposed boundary

1. **The client owns conversation.** It sends a short brief or typed intent to a local stdio process. Its subscription stays in the client. It cannot grant approval. Do not chain an MCP call into another paid model call.
2. **Vibelton owns musical meaning and execution.** Keep theory, deterministic generators, metre and lock handling, validation, job records and rollback in the Python services. Resolve targets locally. Call a proposal-only planner, never today's auto-enqueuing chat endpoint. Future local models can propose the same typed intents without taking over verification.
3. **Keep project contents local.** Allow only opaque handles, numeric summaries and pre-approved result fields. Exclude audio, Set files, paths, names, raw notes, event logs, credentials and arbitrary file access. Do not pass through the raw status response. A cloud client can forward tool outputs to its provider. Show the route before use and restrict unrelated client file and shell access separately. The adapter alone cannot constrain a general-purpose agent outside its tools.
4. **Show the route plainly.** Suggested labels are “Local · no cloud call”, “Codex / Claude Code · your plan · prompts and tool summaries may reach your provider” and “OpenAI API · your key · metered”. If cloud access fails, keep the draft and offer deterministic planning without silently changing billing paths or executing an interpretation.

## Offline MCP prototype

The [tool list](mcp-tools.example.json) is a proposed [MCP discovery result](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) with closed input schemas. It has no connection to Live. A first implementation would omit both execution requests until their gates are proven.

| Tool | Contract |
|---|---|
| `live_status` | Return connection freshness, capabilities, tempo, snapshot ID, opaque targets, visible parameter indexes and bounds. Withhold actionable IDs on stale state. |
| `theory_card` | Return a local major/minor explanation and optional vibe-based progression. |
| `plan_local` | Generate a deterministic proposal without a cloud request or queue write. Mark unsupported steps explicitly. |
| `composition_compile` | Compile a saved revision or section to timing and lock summaries. Never invoke the Live-writing section preview. |
| `preview_batch` | Validate a fresh snapshot and 1–16 typed intents. Return a short-lived preview ID, proposed changes, warnings, undo eligibility and verification requirements. |
| `request_apply` | Submit the preview ID and idempotency key for local approval. Return the same job for duplicate requests. Reject changed payloads under the same key. |
| `job_status` | Report waiting for approval, queued, executing, read back, partial, failed or interrupted. Give each action's requested and observed values and unresolved changes. |
| `preview_rollback` | Inspect only recorded, verified effects, including an eligible subset of a partial job. Show moved, edited or uncertain targets that will be skipped. |
| `request_rollback` | Require a separate rollback preview, idempotency key and fresh local approval. Read back restoration before reporting it. |

The prototype deliberately narrows dispatch. It models `set_tempo` (40–240 BPM), `set_track_mixer` (pan), `set_device_parameter` (visible indexes and range) and `apply_arrangement_copies` (an existing reviewed plan). These are proposal shapes, not a promise that any combination can execute today. The server maps opaque IDs and pan into Production's actual target and values fields. Standalone tempo needs a reversible execution path. Any unsupported step blocks the entire batch. Transport, MIDI edits, scene creation, imports, browser loading and Finisher can appear in proposal summaries only. Internal probes and arbitrary commands stay private.

### Example exchange using synthetic data

After `live_status` returns snapshot `s1` and track handle `t1`, the agent could call `preview_batch` with this input.

```json
{"snapshot_id":"s1","actions":[{"type":"set_track_mixer","track_id":"t1","pan":-0.2}]}
```

The expected result on today's bridge is a blocked preview. The following is illustrative.

```json
{"preview_id":"p1","changes":[{"track_id":"t1","pan_before":0.0,"pan_requested":-0.2}],"can_apply":false,"reason":"single_undo_unverified"}
```

### What would qualify a batch for execution

- Bind the reviewed preview to the Set, session, source revision, exact typed changes and expected before-values. Recheck them immediately before execution. Require a named working copy and a server-recorded local approval. Destructive actions require a local hold, release cancels. A model flag cannot substitute for approval.
- Capture inverses before writing and durably mark each attempted write before invoking Live. Execute only a proven synchronous group as one native undo step. Close the group even on errors, stop at the first mismatch and reconcile observed state. Exclude deferred operations until they pass their own proof. Grouping does not guarantee atomic rollback.
- In a named disposable Live copy, verify two edits against intended values, then show that one native Undo restores both and preserves an unrelated earlier edit. Separately test explicit recorded rollback, stale targets, moved material, a quantized mismatch, duplicate requests and restart during execution. Require before/after evidence from the bridge and Live UI. Until then report single undo as unavailable.
- Keep partial or uncertain effects visible. Never automatically retry, issue a blind global Undo or call queue completion verification. Keep Composition's marker attestation and listening judgement separate.

## External evidence and limits

- [SMYLZ Producer](https://smylzmusic.com/p/smylz-producer) advertises €39.99 plus applicable tax, existing Codex or Claude access, local plug-ins and Splice on Live 12.3+. Its product page does not establish the exact transport implementation. [Ableton](https://help.ableton.com/hc/en-us/articles/22060471916316-Splice-integration-in-Ableton-Live-FAQ) confirms in-app browsing and licensing. That alone establishes no supported Remote Script search API.
- [Maestra Connect](https://maestralabs.com/learn/connect-codex-ableton) explicitly advertises local MCP, readbacks and single-undo batches. [Maestra documentation](https://maestralabs.com/learn) describes plug-in control, local sample indexing and version-dependent automation. Its [FAQ](https://maestralabs.com/faq) lists 450 monthly free credits, €9.99/month Producer, Ear and prior-Set rack reuse. It distinguishes EU inference from US Turbo routing. Claims that competitors lack safety checks or that all processing is EU-only are too broad.
- [StudioPilot](https://www.studiopilotmusic.com/) advertises 200+ actions. Its [product guide](https://www.studiopilotmusic.com/what-is-studiopilot) describes £19.99–£64.99 monthly plans, the £24.99 kit and spectral inspection. The optional pack workflow uploads the chosen file for separation, which conflicts with Vibelton's local-audio requirement.
- These are published vendor claims, not hands-on evaluations. The named Serum demonstrations were not independently reproduced. A generated preset would not by itself prove reliable loading and parameter readback inside Live. No decision here depends on those demos or on exclusive ownership of theory features.
