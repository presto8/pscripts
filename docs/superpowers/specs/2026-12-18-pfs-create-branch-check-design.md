# PFS create-branch eligibility check design

## Intent

Warn when a mergerfs mount cannot accept new files because every branch is
filtered by its runtime `minfreespace` threshold or by a read-only / no-create
branch mode. This is the state that produces `EROFS` on `touch` even while
`df` still reports free space. The warning should count as degraded because
writes are actually broken.

## Approaches considered

- **Startup configuration:** evaluate `pools` branch modes and
  `mergerfs_options.minfreespace`. Simple, but misses runtime changes made
  through `/mountpoint/.mergerfs` xattrs after mounting.
- **Runtime xattrs (selected):** read `user.mergerfs.branches` and
  `user.mergerfs.minfreespace` from the live mount, and inspect each branch
  with `statvfs()`. Reflects post-mount changes as they actually are now.

## Design

- Add `Mergerfs._create_branch_check(self) -> str | None`, called from
  `Mergerfs.degraded` after the existing structural mount checks.
- Read `user.mergerfs.branches` and `user.mergerfs.minfreespace` from
  `<mountpoint>/.mergerfs` with `os.getxattr()`. If either cannot be read,
  return `None` rather than raising a false alarm.
- Parse size values as decimal byte counts or with binary `K`/`M`/`G`/`T`
  suffixes. Parse the colon-delimited branch list where each entry is
  `path[=MODE[,MINFREE]]`; default mode is `RW`, and the per-branch minimum
  falls back to the runtime global `minfreespace`.
- Classify each branch:
  - `RO`/`NC` branch mode → counted in `ro_nc`;
  - `statvfs()` fails or reports `ST_RDONLY` → counted in `ro_nc`;
  - available bytes (`f_bavail * f_frsize`) below its effective minfreespace
    → counted in `low`;
  - otherwise the branch is eligible for creates.
- If at least one branch is eligible, return `None`.
- If none is eligible, return a degraded reason of the form
  `NO-CREATE-BRANCH(minfreespace=<gb>,ro_nc=<n>,low=<m>)`, using existing
  `gb()` formatting for the runtime global threshold.
- Append that reason to `degraded`, so the status line shows `DEGRADED ...`,
  `online` is false, and the process exits non-zero.
- Runtime xattr changes are not persisted by design; once persisted (or after
  a remount reverts them), the check reflects the new runtime state.

## Scope and constraints

- Changes only `pfs/pfs` and a new `pfs/test_create_branch_check.py`.
- Does not alter mounting, ZFS slop, low-free-space, capacity checks, or
  existing branch-mode configuration.
- No external command dependency: xattrs are read through Python's `os`
  module; no `getfattr` required.

## Verification

Unit tests with mocked xattrs and `statvfs` cover: all branches rejected
(`RO`/`NC` + below threshold), one eligible branch stays online, runtime
`minfreespace` wins over configured options, per-branch minfreespace
override, read-only `statvfs` counted as blocked, missing xattrs skip the
check, size suffix parsing, and `degraded` wiring. Run with
`python3 -m unittest discover -s pfs -p 'test_create_branch_check.py' -v`
and `python3 -m py_compile pfs/pfs pfs/test_create_branch_check.py`.
