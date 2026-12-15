# pfs read-only mount guard

## Intent

Prevent `pfs mount` from silently attaching a pool as writable when its ZFS
`readonly` property was left on by an earlier read-only configuration. Offer an
explicit `pfs mount --fix` path to clear that stale setting.

## Root cause and current behavior

`Pool.check_properties()` sets `readonly=on` for `RO` and `NC` branch modes, but
does not set it back off when a pool is later configured as writable. The mount
flow does not compare the current property against the desired configuration
before using the pool. As a result, a writable-configured dataset can remain
ZFS-read-only without a warning.

## Approaches

1. **Strict guard:** reject every dataset with `readonly=on`. This would also
   reject intentionally configured `RO`/`NC` branches.
2. **Config-aware guard (selected):** compare the current ZFS property with the
   effective configured intent. Allow deliberate read-only configuration;
   reject stale `readonly=on` when the config intends writable access. With
   `--fix`, explicitly set the stale property to `off` and verify the change.
3. **Silent repair:** automatically set `readonly=off` for writable configs.
   This is not selected because it changes a safety property without an
   explicit opt-in.

## Behavior

- Add `--fix` to the `mount` subcommand (`pfs mount --fix`); it is off by
  default.
- Determine expected `readonly` using the same precedence as property
  configuration: explicit `zfs_properties.readonly` overrides the branch-mode
  default; otherwise `RO`/`NC` expects `on` and writable modes expect `off`.
- During the mount flow, check every pool, including one already mounted. If
  the property is unexpectedly `on`, print a prominent error naming the pool,
  refuse to mount the mergerfs, and suggest `pfs mount --fix`.
- With `--fix`, run `sudo zfs set readonly=off <dataset>` only for that
  unexpected state, verify it is off, and proceed. Never override an
  intentionally configured read-only pool.
- If changing the property fails or verification still reports `on`, abort
  with a clear error.

## Scope and validation

- Keep the change limited to mount handling and focused tests; do not alter
  behavior for `list`, `unmount`, or snapshot commands.
- Add mocked tests covering default refusal before mounting, successful
  `--fix` ordering, failed property changes, and intentionally read-only config.
- Verify CLI help, run the focused unittest suite, and compile the script.
