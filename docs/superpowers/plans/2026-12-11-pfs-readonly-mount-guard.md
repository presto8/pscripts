# pfs Read-only Mount Guard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop `pfs mount` when a writable-configured pool has stale ZFS `readonly=on`, unless the user explicitly opts into clearing it with `--fix`.

**Architecture:** Add one `Pool` helper to compare the live ZFS property with config intent and optionally clear only unexpected read-only state. Capture the mount-only `--fix` value in `Work` (defaulting to false for direct callers), then thread it through `Mergerfs` and `Pool`; validate pools before mounting and also check pools already mounted.

**Tech Stack:** Python 3, argparse, standard-library `unittest`, mocked subprocess calls.

**Spec:** `docs/superpowers/specs/2026-12-07-pfs-readonly-mount-guard-design.md`

## Global Constraints

- Add `--fix` to the `mount` subcommand (`pfs mount --fix`); it is off by default.
- Explicit `zfs_properties.readonly` overrides the branch-mode default; otherwise `RO`/`NC` expects `on` and writable modes expect `off`.
- Check every pool, including one already mounted; unexpected `readonly=on` must refuse the mergerfs mount and suggest `pfs mount --fix`.
- With `--fix`, run `sudo zfs set readonly=off <dataset>` only for an unexpected state, verify it is off, and never override an intentionally configured read-only pool.
- If changing the property fails or verification still reports `on`, abort with a clear error.
- Keep behavior for `list`, `unmount`, and snapshot commands unchanged.

## Review Focus

- A failed/invalid `zfs get readonly` result must fail closed rather than permit mounting. **Task 1:** test query failure and unexpected output.
- A stale `readonly=on` on a writable config must abort before `zfs mount`. **Task 2:** assert no mount command runs.
- `--fix` must set and verify `readonly=off` before `zfs mount`, and must abort on command or verification failure. **Tasks 1–2:** assert call order and failure behavior.
- A `RO`/`NC` branch or explicit `zfs_properties.readonly=on` is intentional and must not be changed, while explicit `readonly=off` must override the branch mode. **Task 1:** test both configuration sources and the explicit override.
- A pool already mounted outside this invocation must still be checked before mergerfs is attached. **Task 2:** test the already-mounted path.

---

### Task 1: Implement the config-aware readonly check

**Files:**
- Modify: `pfs/pfs` (`Pool` property handling)
- Create: `pfs/test_readonly.py`
- Include: `docs/superpowers/specs/2026-12-07-pfs-readonly-mount-guard-design.md`
- Include: `docs/superpowers/plans/2026-12-11-pfs-readonly-mount-guard.md`

**Interfaces:**
- Produces `Pool.check_readonly(zfs_properties: dict[str, str] | None, fix: bool = False) -> None`.
- Expected state is explicit `zfs_properties['readonly']` when present; otherwise it is `on` for `RO`/`NC` and `off` for writable branch modes.
- Read the live property with `zfs get`; only `on`/`off` are valid. Fail on command failure or invalid output.
- For unexpected `on`, raise `Fail` with a prominent pool-specific message and `pfs mount --fix` hint unless `fix=True`. With `fix=True`, set `readonly=off`, check command success, and read back `off` before returning.

- [ ] **Step 1: Write failing tests**

  In `pfs/test_readonly.py`, load the `pfs` script with `SourceFileLoader` and add tests for:
  - `test_unexpected_readonly_refuses_without_fix`: writable config plus live `on` raises `Fail` and does not issue `zfs set`.
  - `test_fix_clears_and_verifies_readonly`: live `on`, successful set, and read-back `off` returns successfully; assert the set arguments and read-back.
  - `test_intentional_branchmode_readonly_is_preserved`: `RO` and `NC` plus live `on` do not set `off` or raise.
  - `test_explicit_readonly_on_is_preserved`: explicit `zfs_properties={'readonly': 'on'}` is treated as intentional.
  - `test_explicit_readonly_off_overrides_branchmode`: explicit `zfs_properties={'readonly': 'off'}` makes a `RO` branch expect writable state and stale live `on` raises.
  - `test_readonly_query_failure_or_invalid_value_fails_closed`: failed `zfs get` or output other than `on`/`off` raises `Fail`.
  - `test_fix_failure_or_readback_on_aborts`: non-zero `zfs set` or a read-back still equal to `on` raises `Fail`.

- [ ] **Step 2: Run the tests and confirm they fail because the checker is not implemented**

  Run: `python3 -m unittest discover -s pfs -p 'test_readonly.py' -v`
  Expected: FAIL with missing `Pool.check_readonly` or its behavior.

- [ ] **Step 3: Implement `Pool.check_readonly` in `pfs/pfs`**

  Keep the live property query and optional mutation in this helper. Include stderr/return-code details in user-facing failures without dumping a successful `CompletedProcess` object.

- [ ] **Step 4: Run the focused tests**

  Run: `python3 -m unittest discover -s pfs -p 'test_readonly.py' -v`
  Expected: all Task 1 tests PASS.

- [ ] **Step 5: Commit Task 1**

  ```bash
  git add pfs/pfs pfs/test_readonly.py docs/superpowers/specs/2026-12-07-pfs-readonly-mount-guard-design.md docs/superpowers/plans/2026-12-11-pfs-readonly-mount-guard.md
  git commit -m "pfs: detect stale readonly properties"
  ```

### Task 2: Guard the mount flow and expose `--fix`

**Files:**
- Modify: `pfs/pfs` (`parse_args`, `Work.mount`, `Pool.mount`, `Mergerfs.mount`, `Mergerfs._mount_pools`)
- Test: `pfs/test_readonly.py`

**Interfaces:**
- `pfs mount --fix` sets `ARGS.fix`; `process_fs` captures it in `Work.fix_readonly` using a false default, and all other subcommands remain unchanged.
- `Work.fix_readonly: bool = False` keeps direct `Work(fs).mount()` callers independent of module-level CLI state.
- `Pool.mount(passphrase, zfs_properties, fix_readonly=False)` imports the pool, checks readonly before `zfs mount`, then preserves the current load-key, mount, and property-check order.
- `Mergerfs.mount(fix_readonly=False)` forwards the flag to `_mount_pools(fix_readonly=False)`.
- `_mount_pools` checks already-mounted pools too, before mergerfs is mounted.

- [ ] **Step 1: Write failing mount-flow tests**

  Add tests to `pfs/test_readonly.py`:
  - `test_mount_refuses_before_zfs_mount`: stale readonly on an unmounted writable pool raises before any `zfs mount` call.
  - `test_mount_fix_clears_readonly_before_zfs_mount`: `zfs set readonly=off` and read-back occur before `zfs mount`.
  - `test_already_mounted_pool_is_checked`: `_mount_pools` checks a mounted pool and propagates `Fail` before `_mount_mergerfs` can run.
  - `test_work_mount_routes_fix_to_pool`: `Work.mount` → `Mergerfs.mount` → `_mount_pools` forwards the enabled flag to the pool.
  - `test_process_fs_passes_mount_fix`: the CLI mount option reaches `Work.fix_readonly` through `process_fs`.
  - `test_mount_help_documents_fix`: `python3 pfs/pfs mount --help` shows `--fix` and its behavior.

- [ ] **Step 2: Run the tests and confirm the mount-flow cases fail**

  Run: `python3 -m unittest discover -s pfs -p 'test_readonly.py' -v`
  Expected: mount-flow tests FAIL because `--fix` is not wired and the mount flow skips already-mounted pools.

- [ ] **Step 3: Add `--fix` and wire the guard through the mount flow**

  Add the option to the `mount` subparser. Capture it in `Work.fix_readonly` from `process_fs`, then pass that value through `Work.mount`, `Mergerfs.mount`, and `_mount_pools` to `Pool.mount`; check already-mounted pools before proceeding to `_mount_mergerfs`.

- [ ] **Step 4: Run focused tests, CLI help, and compile checks**

  Run: `python3 -m unittest discover -s pfs -p 'test_readonly.py' -v`
  Expected: all tests PASS.

  Run: `python3 pfs/pfs mount --help`
  Expected: help shows `--fix` and describes clearing unexpected `readonly=on`.

  Run: `python3 -m py_compile pfs/pfs`
  Expected: exit status 0.

- [ ] **Step 5: Commit Task 2**

  ```bash
  git add pfs/pfs pfs/test_readonly.py docs/superpowers/plans/2026-12-11-pfs-readonly-mount-guard.md
  git commit -m "pfs: refuse stale readonly mounts"
  ```
