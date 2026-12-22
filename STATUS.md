# Vibelton status · 22 December 2026

## Done

- Audited local branch `fix/popout-button` at `f172a0d` and the existing working changes separately. Preserved the earlier audit, project status and unfinished Taste work.
- Reviewed the bridge, planner, UI and verification reports. Reproduced failure paths on isolated fixtures. Checked the source installed in the macOS User Library against all four repository Remote Script Python files. All four match.
- Ran Python discovery on both snapshots. Site packages shadow the repository's tests on this Mac. With site packages disabled, 445 tests passed at the baseline and 476 in the working snapshot.

- Published the [Phase 0 audit](docs/phase-0-audit.md) and [Phase 1 recommendation](docs/phase-1-architecture.md). Validated all nine [offline tool schemas](docs/mcp-tools.example.json) with nine accepted and 26 rejected examples. No MCP server was implemented or enabled.

## In progress

- Jim approved hybrid MCP on 22 December. Step 1 is in progress. Restore normal test discovery, reproduce the four safety cases before patching, verify fixes and document the counterexamples. Update the README and schedule real Live verification.

## Blocked or awaiting a decision

- Live verification is unavailable. The status URL returned HTTP 404 and the last bridge state is disconnected. No restart, installation, Set operation or Live command was attempted.
- Stop after Step 1 for review. Read-only MCP comes next. MCP writes require separate approval and real Live evidence of native single undo.
- Agent-driven writes would require verified native single undo and a way to reconcile failed readbacks. Fake-host probes reproduced a changed value reported as Failed and a muted original after a failed duplicate.

## Decisions

- Keep the runtime and safety model unchanged for this audit. Use isolated source copies without local secrets or the real command queue.
- Distinguish a queued request, handler completion, verified readback and human listening. Existing evidence shows they can diverge.
- Recommend option B. An optional local MCP adapter lets eligible subscribers use their client while retaining no-key planning and optional direct API access. Keep the shared safety checks local and begin with read-only tools and proposals.
