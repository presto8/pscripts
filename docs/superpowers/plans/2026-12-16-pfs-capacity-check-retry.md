# PFS Capacity Check Retry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Avoid transient `EXPECTED` degraded reports by retrying capacity mismatches while preserving persistent mismatch detection.

**Architecture:** Add one internal capacity-check helper to `pfs/pfs` that refreshes per-pool and mergerfs totals, performs three exact comparisons at one-second intervals only when mismatched, and returns the final sample. Reuse one report/status evaluation for CLI output and exit status. Cover the retry behavior with dependency-free `unittest` tests that mock disk usage and sleep.

**Tech Stack:** Python standard library; `unittest` and `unittest.mock`.

**Spec:** `docs/superpowers/specs/2026-12-16-pfs-capacity-check-retry-design.md`

## Global Constraints

- Use three attempts total, one second apart, and retry only after an initial mismatch.
- Compare exact byte counts; do not add a tolerance.
- A persistent mismatch remains degraded and includes exact actual and expected byte totals.
- Use the final capacity sample for both the displayed mergerfs total and the capacity decision.
- Reuse one status evaluation for the printed CLI report and exit status.
- Do not change low-free-space, ZFS slop, mount behavior, or pool configuration.
- The retry adds at most two seconds, only after an initial mismatch.

## Review Focus

- **No mismatch initially:** there must be one sample and no sleep; covered by `test_matching_capacity_does_not_retry`.
- **Transient mismatch:** a later matching sample must clear `EXPECTED`; covered by `test_transient_mismatch_clears_after_retry`.
- **Persistent mismatch:** three failed samples must remain degraded and include exact totals; covered by `test_persistent_mismatch_reports_exact_totals`.
- **Retry bounds:** sleep only between attempts, never after the final attempt; asserted in the transient and persistent tests.
- **Reported sample consistency:** the displayed total must be the final capacity sample used for the decision; covered by `test_repr_uses_final_capacity_sample`.
- **Structural degradation:** missing pools or incomplete mergerfs mounts must short-circuit before capacity retries; covered by `test_incomplete_mount_skips_capacity_retry`.
- **CLI consistency:** output and exit status use one evaluation; covered by `test_process_fs_reuses_one_status_for_output_and_exit_status`.

---

### Task 1: Retry and report capacity mismatches

**Files:**
- Create: `pfs/test_capacity_check.py`
- Modify: `pfs/pfs` (`process_fs`, `Mergerfs` capacity comparison and representation)

**Interfaces:**
- Add `Mergerfs._capacity_check(self) -> tuple[int, int, bool]`, returning `(actual_total_bytes, expected_total_bytes, mismatch)` from the final attempt.
- The helper re-reads `shutil.disk_usage(self.mountpoint).total` and the total for each pool mountpoint on each attempt. It makes three attempts total, calls `time.sleep(1)` only between mismatched attempts, and compares exact totals.
- Add `Mergerfs._status(self) -> tuple[list[str], tuple[int, int, bool] | None]`; preserve the existing pool-mounted and mergerfs-complete short circuits, then run `_capacity_check` only if those checks pass. Return the final capacity result alongside errors, or `None` when capacity was not checked.
- Add `Mergerfs.report(self) -> tuple[str, bool]` to format the report and return its online result from one `_status()` evaluation. Use it from both `Mergerfs.__repr__` and `process_fs` so normal CLI output and exit status share one retry sequence.
- Keep `Mergerfs.degraded` as the public property, returning the errors from `_status()`. Include `actual_bytes=<n> expected_bytes=<n>` in a persistent mismatch reason.
- Ensure `Mergerfs.__repr__` calls `_status()` once and uses its final actual total for the displayed `total` and its errors for status. If structural checks short-circuit, retain the existing total display behavior.
- Tests load the extensionless script using `importlib.machinery.SourceFileLoader`, following existing repository test conventions.

- [x] **Step 1: Write failing tests**

Create `pfs/test_capacity_check.py` with `unittest` tests for:

```python
test_matching_capacity_does_not_retry
test_transient_mismatch_clears_after_retry
test_persistent_mismatch_reports_exact_totals
test_repr_uses_final_capacity_sample
test_incomplete_mount_skips_capacity_retry
test_process_fs_reuses_one_status_for_output_and_exit_status
```

Mock per-pool and mergerfs `shutil.disk_usage` samples, `time.sleep`, and the mount/source checks required by `Mergerfs.degraded`. Assert exact retry counts, sleep calls, status reason, raw byte diagnostics, and displayed final total.

- [x] **Step 2: Run the tests and verify they fail for the missing retry behavior**

Run from the repository root: `python3 -m unittest discover -s pfs -p 'test_capacity_check.py' -v`

Expected: the tests fail because capacity is currently compared using cached pool totals and there is no bounded retry or final-sample reporting.

- [x] **Step 3: Implement `Mergerfs._capacity_check(self) -> tuple[int, int, bool]` in `pfs/pfs`**

Refresh pool and mergerfs totals on every attempt; retry a mismatch up to two times with one-second sleeps between attempts. Return the final exact totals and mismatch flag. Do not retry matching samples.

- [x] **Step 4: Integrate the final sample into degraded status, representation, and CLI result**

Use the helper for the `EXPECTED` decision and exact diagnostic. Make `report()` use the returned final mergerfs total and mismatch result rather than performing a separate capacity comparison; route `__repr__` and `process_fs` through the same single report result.

- [x] **Step 5: Run focused tests and syntax verification**

Run: `python3 -m unittest discover -s pfs -p 'test_capacity_check.py' -v`

Expected: all six tests pass.

Run: `python3 -m py_compile pfs/pfs pfs/test_capacity_check.py`

Expected: exit status 0.
