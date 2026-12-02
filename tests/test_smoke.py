"""End-to-end smoke run against a throwaway HOME: capture -> ${VAR} templates -> apply, JSON and TOML."""
import json

from conftest import BS, WIN, es

SETTINGS = ("claude-settings", "settings.json")


def test_json_and_toml_round_trip_through_templates_with_windows_paths(ws, capsys):
    ws.write_local(vars={"WINROOT": WIN})
    live_json, live_toml = ws.cfg / "settings.json", ws.codex / "config.toml"
    low = WIN.lower()
    json_bytes = (json.dumps({"esc": WIN + BS + "sub", "lower": low, "home": str(ws.home)}, indent=1) + "\n").encode()
    toml_bytes = ("[projects.'" + low + "']\n"                                  # lower-case key, literal string
                  'trust_level = "trusted"\n\n[other]\n'
                  'lower_esc = "' + low.replace(BS, BS + BS) + BS + BS + 'bin"\n'   # lower + esc in a basic string
                  'fwd = "' + WIN.replace(BS, "/") + '/x"\n'
                  "plain = '" + WIN + "'\n").encode()
    live_json.write_bytes(json_bytes)
    live_toml.write_bytes(toml_bytes)

    assert es.main(["--root", str(ws.root), "capture"], env=ws.env) == 0
    tj = ws.tpl(*SETTINGS).read_text("utf-8")
    tt = ws.tpl("codex-config", "config.toml").read_text("utf-8")
    for want in ("${WINROOT:esc}", "${WINROOT:lower,esc}", "${HOME"):
        assert want in tj
    for want in ("${WINROOT:lower}", "${WINROOT:lower,esc}", "${WINROOT:fwd}", "${WINROOT}"):
        assert want in tt
    assert WIN not in tj + tt and str(ws.home) not in tj

    live_json.unlink()
    live_toml.unlink()
    (ws.root / ".envsync" / "state.json").unlink()                             # a machine with no history
    assert es.main(["--root", str(ws.root), "apply"], env=ws.env) == 0
    assert live_json.read_bytes() == json_bytes and live_toml.read_bytes() == toml_bytes
    assert es.main(["--root", str(ws.root), "status"], env=ws.env) == 0
    assert "nothing to do" in capsys.readouterr().out.splitlines()[-1]
