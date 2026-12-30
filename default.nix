# NixOS: nix-build ./default.nix -o ./initial-runtime
# Then run ./initial-runtime/bin/trailhistory. For later builds use another -o.
# Keep the first result link as a GC root. The existing installer and its
# optional XDG login entry retain the original store paths across upgrades.
# CI: nix-build ./default.nix -A tests.smoke --no-out-link
# VM: nix-build ./default.nix -A tests.nixos --no-out-link  (Linux with KVM)
{ pkgs ? import <nixpkgs> { } }:
let
  inherit (pkgs) lib;
  manifest = builtins.fromJSON (builtins.readFile ./manifest.json);
  python = pkgs.python313.withPackages (ps: [ ps.tkinter ps.pynacl ]);
  tools = lib.makeBinPath [ pkgs.git pkgs.gitleaks ];

  # Never copy the checkout (including local archives) into the shared store.
  files = manifest.runtime ++ [ "manifest.json" "setup.py" "LICENSE" "AGENT_GUIDE.md" ];
  copyFile = name:
    let file = ./. + "/${name}";
    in
    assert builtins.match "[a-zA-Z0-9][a-zA-Z0-9_.-]*" name != null;
    assert builtins.readFileType file == "regular";
    ''install -Dm644 ${file} "$app/${name}"'';

  package = pkgs.runCommand "trailhistory-${manifest.version}-${toString manifest.build}" {
    nativeBuildInputs = [ pkgs.makeWrapper ];
    passthru.tests = { inherit smoke nixos; };
    meta = {
      mainProgram = "trailhistory";
      description = "Local project history for coding assistants (MITNC-1.1)";
      platforms = lib.platforms.linux;
    };
  } ''
    app="$out/share/trailhistory"
    ${lib.concatMapStringsSep "\n" copyFile files}
    makeWrapper ${python}/bin/python3 "$out/bin/trailhistory" \
      --prefix PATH : "${tools}" --add-flags "-IB $app/launcher.py"

    icon="$out/share/icons/hicolor/256x256/apps/trailhistory.png"
    mkdir -p "$(dirname "$icon")" "$out/share/applications"
    ${python}/bin/python3 -IB -c \
      'import runpy, sys; sys.stdout.buffer.write(runpy.run_path(sys.argv[1])["png"](256))' \
      "$app/artwork.py" > "$icon"
    cat > "$out/share/applications/trailhistory.desktop" <<EOF
    [Desktop Entry]
    Type=Application
    Name=TrailHistory
    Exec=$out/bin/trailhistory
    Icon=$icon
    Terminal=false
    Categories=Development;Utility;
    EOF
  '';

  # Verify the desktop command actually maps a window in an isolated display.
  checkWindow = ''
    export PATH="${lib.makeBinPath [ pkgs.xvfb-run pkgs.xdotool ]}:${tools}:$PATH"
    test -s "${package}/share/icons/hicolor/256x256/apps/trailhistory.png"
    grep -Fx "Exec=${package}/bin/trailhistory" "${package}/share/applications/trailhistory.desktop"
    xvfb-run -a timeout 30 bash -eu -c '
      "${package}/bin/trailhistory" &
      pid=$!
      trap "kill $pid 2>/dev/null || true" EXIT
      xdotool search --sync --onlyvisible --name "^TrailHistory" >/dev/null
    '
  '';

  smoke = pkgs.runCommand "trailhistory-smoke" { } ''
    export HOME="$TMPDIR/home"
    mkdir -p "$HOME" "$TMPDIR/project/src"
    printf 'print("hello")\n' > "$TMPDIR/project/src/sample.py"
    app="${package}/share/trailhistory"
    test -s "$app/AGENT_GUIDE.md"
    ${checkWindow}
    ${python}/bin/python3 -IB "$app/setup.py" install "$TMPDIR/project" --scope src --no-start
    store="$HOME/.local/share/trail-history"
    head=$(git --git-dir="$store/history.git" rev-parse main)
    ${python}/bin/python3 -IB "$app/setup.py" upgrade
    test "$(git --git-dir="$store/history.git" rev-parse main)" = "$head"
    ${python}/bin/python3 -IB "$app/setup.py" check
    ${python}/bin/python3 -IB - <<'PY'
    import json, pathlib, runpy, subprocess
    home = pathlib.Path.home()
    store = home / ".local/share/trail-history"
    cfg = json.loads((store / "settings.json").read_text())
    for key in ("python", "git", "scanner"):
        assert cfg[key].startswith("${builtins.storeDir}/"), (key, cfg[key])
    subprocess.run([cfg["python"], "-IB", "-c", "import tkinter, _tkinter, nacl.public"], check=True, env={})
    path, entry = runpy.run_path(str(store / "startup.py"))["entry"](home, cfg["python"], store)
    assert path.parent.name == "autostart" and not path.exists()
    assert f'Exec="{cfg["python"]}" -IB "{store / "login.py"}"' in entry.decode()
    PY
    ${python}/bin/python3 -IB "$app/setup.py" uninstall
    touch "$out"
  '';

  vmProbe = pkgs.writeShellScript "trailhistory-vm-test" ''
    set -eu
    test "$EUID" -ne 0
    test "$HOME" = /home/tester
    test -z "''${NIX_LD-}"
    test "$(readlink -f "$(command -v trailhistory)")" = "${package}/bin/trailhistory"
    ${checkWindow}

    # Keep tests out of the package. The portable login test resolves setup.py
    # relative to tests/ and exercises the actual read-only installer in store.
    work=$(mktemp -d)
    mkdir "$work/tests"
    cp ${./tests/login.py} "$work/tests/login.py"
    ln -s "${package}/share/trailhistory/setup.py" "$work/setup.py"
    ${python}/bin/python3 -IB "$work/tests/login.py"
  '';

  nixos = pkgs.testers.runNixOSTest {
    name = "trailhistory";
    nodes.machine = {
      programs.nix-ld.enable = false;
      users.users.tester.isNormalUser = true;
      environment.systemPackages = [ package ];
      virtualisation.additionalPaths = [ vmProbe ];
      virtualisation.memorySize = 1024;
    };
    testScript = ''
      from datetime import timedelta

      machine.wait_for_unit("multi-user.target")
      machine.succeed("test ! -e /run/current-system/sw/share/nix-ld")
      machine.succeed("su - tester -c ${vmProbe}", timeout=timedelta(minutes=5))
    '';
  };
in
package
