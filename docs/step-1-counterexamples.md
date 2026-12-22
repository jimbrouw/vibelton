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

**Open** — Found on 22 December after the four fixes. A Production handler that reports failure through its callback returns normally, so the command logs `command_complete` while the execution file says `Failed`. Reproduced with a failing Session-to-Arrangement handler. See [scope and consequences](step-1-live.md#ce-06--a-failed-job-can-still-log-completion). No regression test is committed yet, because it would fail.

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
