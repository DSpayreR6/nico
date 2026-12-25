{ pkgs ? import <nixpkgs> {} }:

# Draft of NiCo Terminal (manifest, "Vorhaben NiCo Terminal", step 1).
# Start: nix-shell prototypes/nico-terminal/shell.nix --run "python prototypes/nico-terminal/draft.py"
pkgs.mkShell {
  packages = [
    (pkgs.python3.withPackages (ps: [ ps.textual ]))
  ];
}
