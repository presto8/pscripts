{
  description = "A collection of helpful scripts";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = nixpkgs.lib.genAttrs systems;
    in
    {
      packages = forAllSystems (system:
        let
          pkgs = import nixpkgs { inherit system; };
        in
        {
          default = pkgs.stdenvNoCC.mkDerivation {
            pname = "pscripts";
            version = nixpkgs.lib.strings.trim (builtins.readFile ./VERSION);
            src = self;

            nativeBuildInputs = [ pkgs.python3 ];

            dontBuild = true;

            postPatch = ''
              patchShebangs .
            '';

            installPhase = ''
              runHook preInstall
              install -d "$out/bin"

              for script in */*; do
                if [ -f "$script" ] && [ -x "$script" ]; then
                  install -m755 "$script" "$out/bin/$(basename "$script")"
                fi
              done

              runHook postInstall
            '';

            meta.description = "A collection of helpful scripts";
          };
        });

      overlays.default = final: _prev: {
        pscripts = self.packages.${final.stdenv.hostPlatform.system}.default;
      };
    };
}
