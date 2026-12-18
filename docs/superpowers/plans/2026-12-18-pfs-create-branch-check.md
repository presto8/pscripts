# PFS Create-Branch Eligibility Check Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `pfs` report a degraded state when a mounted mergerfs pool has no branch eligible for new files under its live runtime xattrs.

**Architecture:** Add small parsing helpers and `Mergerfs._create_branch_check()` to `pfs/pfs`; it reads branch/minfreespace runtime xattrs via `os.getxattr`, classifies branches using `os.statvfs`, and feeds a `NO-CREATE-BRANCH(...)` reason into `Mergerfs.degraded`. Dependency-free `unittest` tests mock xattrs/statvfs and run through `SourceFileLoader`.

**Tech Stack:** Python standard library (`os`, `unittest`, `unittest.mock`, `importlib.machinery`).

**Spec:** `docs/superpowers/specs/2026-12-18-pfs-create-branch-check-design.md`

## Global Constraints

- Read runtime xattrs `user.mergerfs.branches` and `user.mergerfs.minfreespace`; do not use startup config for threshold or modes.
- Return `None` if runtime xattrs cannot be read.
- Reason format: `NO-CREATE-BRANCH(minfreespace=<gb>,ro_nc=<n>,low=<m>)`, using existing `gb()` formatting.
- No changes to mount behavior, ZFS slop checks, low-free-space logic, or existing config parsing.
- No `getfattr`/external command dependency for the check.

## Review Focus

- Runtime threshold changed after mounting must be honored over configured `mergerfs_options`.
- A per-branch minfreespace override must win over the global runtime threshold.
- A single eligible branch must keep the filesystem online even when other branches are RO/NC/read-only.
- Missing or unreadable runtime xattrs must not trigger degraded.
- A read-only underlying filesystem (`ST_RDONLY`) must be treated as blocked like `RO`/`NC`.

---

### Task 1: Create-branch eligibility check

**Files:**
- Modify: `pfs/pfs`
- Test: `pfs/test_create_branch_check.py`

**Interfaces:**
- `parse_size(value: str) -> int` — parse decimal bytes or binary `K`/`M`/`G`/`T` suffix (case-insensitive), raising `ValueError` on invalid input.
- `@dataclass class BranchSpec: path: str; mode: str = "RW"; minfreespace: int | None = None`
- `parse_branches(value: str) -> list[BranchSpec]` — split colon-delimited entries, first `=` separates path from `MODE[,MINFREE]`; mode uppercased, default `RW`; empty entries skipped.
- `Mergerfs._create_branch_check(self) -> str | None` — read runtime xattrs from `os.path.join(self.mountpoint, ".mergerfs")`, classify branches, return reason when zero eligible.
- `Mergerfs.degraded` appends `_create_branch_check()` result when non-`None`.

- [ ] **Step 1: Write failing tests**

Create `pfs/test_create_branch_check.py` loading `pfs/pfs` with `importlib.machinery.SourceFileLoader` + `importlib.util`, registering `sys.modules[spec.name]` before `exec_module`. Include `unittest` tests:

```python
from unittest.mock import patch
import os

# Helpers
def statvfs(free: int, readonly: bool = False):
    return SimpleNamespace(f_flag=os.ST_RDONLY if readonly else 0, f_bavail=free, f_frsize=1)

def xattrs(branches: str, minfree: str):
    return {
        "user.mergerfs.branches": branches.encode(),
        "user.mergerfs.minfreespace": minfree.encode(),
    }

test_parse_size_suffixes()
test_no_eligible_branch_reports_reason()
test_one_eligible_branch_returns_none()
test_runtime_minfreespace_overrides_config()
test_per_branch_minfreespace_override_excludes_branch()
test_readonly_filesystem_counts_as_ro_nc()
test_missing_xattr_skips_check()
test_degraded_includes_create_branch_reason()
```

Expected failures: missing `parse_size`, `parse_branches`, `BranchSpec`, `_create_branch_check`; `degraded` lacks reason.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m unittest discover -s pfs -p 'test_create_branch_check.py' -v`

Expected: FAIL/ERROR for missing symbols and missing degraded reason.

- [ ] **Step 3: Implement parsing helpers and check in `pfs/pfs`**

Add `parse_size` supporting `K/M/G/T` as powers of 1024 after stripping whitespace and uppercasing suffix; add `BranchSpec` and `parse_branches` parsing each `path[=MODE[,MINFREE]]` entry (`MODE` defaults to `RW`, optional second comma field parsed with `parse_size`). Implement `Mergerfs._create_branch_check`: fetch both xattrs with `os.getxattr`, decode bytes/str, return `None` on `OSError` or parse `ValueError`; parse branch list and global minfreespace; for each branch classify `RO`/`NC` → `ro_nc`, `statvfs` `OSError` or `f_flag & os.ST_RDONLY` → `ro_nc`, `f_bavail * f_frsize < (branch.minfreespace or global)` → `low`, else eligible. Return `None` if eligible non-empty; else `f"NO-CREATE-BRANCH(minfreespace={gb(global_minfreespace)},ro_nc={ro_nc},low={low})"`. Import `BranchSpec` dataclass usage if needed and ensure `degraded` appends the reason after `LOW-FREE-SPACE` (before slop check).

- [ ] **Step 4: Run tests and verify pass**

Run: `python3 -m unittest discover -s pfs -p 'test_create_branch_check.py' -v`

Expected: all tests PASS.

- [ ] **Step 5: Syntax check**

Run: `python3 -m py_compile pfs/pfs pfs/test_create_branch_check.py`

Expected: exit status 0.
