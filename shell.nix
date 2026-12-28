{ pkgs ? import <nixpkgs> {} }:
pkgs.mkShell {
  buildInputs = [
    pkgs.python3
    pkgs.python3Packages.flask
    pkgs.python3Packages.tree-sitter
    pkgs.python3Packages.jeepney   # NiCo Tray (tray over D-Bus)
    pkgs.python3Packages.textual   # NiCo Terminal (console interface)
    pkgs.dbus                      # dbus-run-session for the tray tests
    pkgs.tree-sitter-grammars.tree-sitter-nix
    pkgs.mkpasswd                  # initial passwords as hash (userpass.py)
  ];

  shellHook = ''
    export TREE_SITTER_NIX_GRAMMAR="${pkgs.tree-sitter-grammars.tree-sitter-nix}/parser"
  '';
}
