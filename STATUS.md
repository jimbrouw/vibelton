# Vibelton status · 22 December 2026

## Done

- Audited local branch `fix/popout-button` at `f172a0d` and the existing working changes separately. Preserved the earlier audit, project status and unfinished Taste work.
- Reviewed the bridge, planner, UI and verification reports. Reproduced failure paths on isolated fixtures. Checked the source installed in the macOS User Library against all four repository Remote Script Python files. All four match.
- Ran Python discovery on both snapshots. Site packages shadow the repository's tests on this Mac. With site packages disabled, 445 tests passed at the baseline and 476 in the working snapshot.

## In progress

- Consolidating the evidence and validating the proposed MCP tool list as an offline design exercise.

## Blocked or awaiting a decision

- Live verification is unavailable. The status URL returned HTTP 404 and the last bridge state is disconnected. No restart, installation, Set operation or Live command was attempted.
- Jim chooses the architecture before implementation or Phase 2. Changes to confirmation, review or recovery require separate approval.

## Decisions

- Keep the runtime and safety model unchanged for this audit. Use isolated source copies without local secrets or the real command queue.
- Distinguish a queued request, handler completion, verified readback and human listening. Existing evidence shows they can diverge.
