# PFS capacity-check retry design

## Intent

Avoid transient `EXPECTED_<size>_TB` degraded reports when pool and mergerfs
capacity samples differ briefly. Preserve detection of persistent capacity
mismatches, which can indicate a missing or undersized branch.

## Approaches considered

- **Operational rerun:** no code change, but alerts can remain noisy.
- **Tolerance threshold:** simple, but risks masking a real capacity shortfall.
- **Bounded retry (selected):** re-sample on mismatch and report degraded only
  if it persists. This handles transient inconsistencies without weakening the
  capacity invariant.

## Design

- Leave pool-mount and mergerfs-completeness checks unchanged.
- When the capacity comparison fails, refresh each pool's total and the
  mergerfs total, then retry after a short delay. Use three attempts total,
  one second apart, and only retain `EXPECTED` if the mismatch remains on all
  attempts.
- Do not add a byte tolerance; continue comparing exact byte counts.
- Include exact expected and actual byte totals in a persistent mismatch
  diagnostic, while retaining the existing rounded status format for
  compatibility.
- Use the final capacity sample for both the displayed mergerfs total and the
  capacity decision, so the status line describes the check that ran.
- Reuse one status evaluation for the normal CLI's printed report and exit
  status, keeping the retry delay to at most two seconds per invocation and
  ensuring the exit status matches the printed report.
- A persistent mismatch remains degraded; transient mismatches do not.

## Scope and constraints

This changes only the `pfs/pfs` capacity health check. It does not change the
low-free-space threshold, ZFS slop check, mount behavior, or pool configuration.
The retry adds at most two seconds, and only when the initial capacity check
finds a mismatch.

## Verification

Test that a first-sample mismatch followed by matching samples clears, a
persistent mismatch remains degraded with exact diagnostics, and a matching
first sample incurs no retry. Run the existing relevant tests (if any) and
basic syntax checks.
