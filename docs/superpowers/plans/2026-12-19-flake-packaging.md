# pscripts Flake Packaging Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a flake-based NixOS configuration install the pscripts CLI tools from this repository.

**Architecture:** Add a root `flake.nix` with a single derivation that installs the repository's tracked executable scripts into `$out/bin`, preserving command basenames and patching interpreter shebangs. Export the derivation as `packages.<system>.default` and expose it through `overlays.default` as `pkgs.pscripts`.

**Tech Stack:** Nix flakes, nixpkgs `stdenvNoCC`, `python3` for shebang patching.

**Spec:** `docs/superpowers/specs/2026-12-19-flake-packaging-design.md`

## Global Constraints

- Package tracked executable scripts only; do not capture untracked worktree files.
- Preserve each command's basename under `$out/bin`.
- External commands used by the scripts remain the consuming NixOS configuration's responsibility.
- Expose both `packages.<system>.default` and `overlays.default` (`pkgs.pscripts`).
- Do not add a NixOS module or modify scripts.

## Review Focus

- **Interpreter availability:** patch `#!/usr/bin/env python` and shell shebangs to Nix store interpreters; test by building and inspecting generated binaries.
- **Command selection:** only executable files at the repository's current command-directory depth should be installed; verify the output contains all tracked CLI names and no tests or untracked worktree-only commands.
- **Output interface:** `packages.<system>.default` and `overlays.default` must refer to the same derivation; evaluate/build both outputs.

---

### Task 1: Add flake package and overlay

**Files:**
- Create: `flake.nix`

**Interfaces:**
- Produce `packages.<system>.default`, the derivation containing the CLI tools.
- Produce `overlays.default`, adding `pkgs.pscripts` as an alias of that package.

- [x] **Step 1: Add the nixpkgs input and outputs**

Support `x86_64-linux` and `aarch64-linux`; define `packages.<system>.default` and the default overlay without introducing flake-utils.

- [x] **Step 2: Implement the package derivation**

Use `stdenvNoCC`, make Python available for `patchShebangs`, install executable command files from the repository's command directories into `$out/bin` under their basenames, and avoid installing test files or non-executable assets.

- [x] **Step 3: Verify flake evaluation and package build**

Run `nix flake check` and `nix build .#default`; expected: both succeed. Inspect `result/bin` to confirm intended commands are installed with executable permissions and Nix-resolved shebangs. Evaluate the overlay's `pscripts` attribute and confirm it resolves to the same package output.
