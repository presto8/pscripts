# pscripts flake packaging design

## Intent

Allow a flake-based NixOS configuration to install the pscripts command-line
tools directly from this repository.

## Design

Create a root `flake.nix` that packages the repository's tracked executable
scripts into one `pscripts` derivation, preserving each command's basename and
patching its interpreter shebangs for Nix. Expose that derivation as
`packages.<system>.default` and as `overlays.default` (`pkgs.pscripts`), so a
NixOS config can either install the package output directly or use the overlay.
The build should not include untracked worktree files or try to package external
commands used by the scripts; those remain the NixOS configuration's
responsibility.

## Approaches considered

- **One package plus overlay (selected):** simple system-wide installation and
  convenient `pkgs.pscripts` access, with all commands available together.
- **One package per command:** more selective, but adds maintenance and output
  surface without a stated need for separate installation.

## Scope

Add only `flake.nix` and this design document. No NixOS module, dependency
wrappers, or changes to the scripts themselves.
