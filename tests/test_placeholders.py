"""Variables, placeholders and the round trip (design: Variables, Placeholders and round trip)."""
import json

import pytest

from conftest import BS, WIN, es

V = {"WINROOT": WIN}


def test_every_spelling_round_trips():
    text = "\n".join([
        json.dumps({"esc": WIN + BS + "sub"}),                        # JSON: every backslash doubled
        "plain = '" + WIN + "'",                                      # TOML literal string
        "fwd = " + WIN.replace(BS, "/") + "/x",                       # shell command, forward slashes
        "[projects.'" + WIN.lower() + "']",                           # tool that lower-cases paths
        'key = "' + WIN.lower().replace(BS, BS + BS) + '"',           # lower-case in a TOML basic string
    ])
    tpl = es.capture_text(text, V)
    for want in ("${WINROOT:esc}", "${WINROOT}", "${WINROOT:fwd}", "${WINROOT:lower}", "${WINROOT:lower,esc}"):
        assert want in tpl
    assert WIN not in tpl
    assert es.render(tpl, V) == text


def test_boundary_match_must_end_at_a_boundary():
    v = {"LAB": "Lab"}
    assert es.to_template("Labrador Lab-x Lab_y Lab9 Lab. (Lab)", v) == "Labrador Lab-x Lab_y Lab9 ${LAB}. (${LAB})"


def test_longest_rendered_text_wins():
    v = {"HOME": WIN, "WORKSPACE": WIN + BS + "ws"}
    assert es.to_template(WIN + BS + "ws" + BS + "x", v) == "${WORKSPACE}" + BS + "x"
    assert es.to_template(WIN + BS + "other", v) == "${HOME}" + BS + "other"
    # the longer value fails the boundary rule here, so the shorter one still applies
    assert es.to_template(WIN + BS + "ws-x", v) == "${HOME}" + BS + "ws-x"


def test_literal_dollar_brace_is_escaped():
    text = "echo ${HOME} and $${x}"
    tpl = es.capture_text(text, {"HOME": WIN})
    assert tpl == "echo $${HOME} and $$${x}"
    assert es.render(tpl, {"HOME": WIN}) == text


def test_unlisted_case_or_spelling_is_left_alone():
    text = "Q:" + BS + "FIX" + BS + "Proj"
    assert es.to_template(text, V) == text


def test_not_round_trippable_stops_the_capture():
    with pytest.raises(es.EntryError, match="not round-trippable"):
        es.capture_text("$" + WIN, {"HOME": WIN})        # '$' + placeholder would render as an escape


def test_render_names_an_undefined_variable_and_rejects_unknown_modifiers():
    with pytest.raises(es.EntryError, match="NOPE"):
        es.render("x ${NOPE} y", V)
    with pytest.raises(es.EntryError, match="modifier"):
        es.render("${WINROOT:upper}", V)


def test_colliding_spellings_across_variables_are_refused():
    with pytest.raises(es.EnvError, match="same text"):
        es.check_collisions({"A": "Lab", "B": "lab"})          # case-insensitive over every modifier
    with pytest.raises(es.EnvError):
        es.check_collisions({"A": "Q:" + BS + "x" + BS + "y", "B": "Q:" + "/x/y"})   # one is the other's fwd spelling
    es.check_collisions({"A": "Lab", "B": "Other"})


def test_resolution_order_duplicates_and_empty_values(tmp_path):
    manifest = {"env_vars": ["HOME"]}
    local = {"vars": {"X": "1234", "E": ""}, "private": {"P": "a-private-name"}}
    values, private = es.resolve_vars(tmp_path, manifest, local, {"HOME": "/h"})
    assert values["WORKSPACE"] == str(tmp_path) and values["HOME"] == "/h" and values["X"] == "1234"
    assert "E" not in values and private == {"P"}
    with pytest.raises(es.EnvError, match="twice"):
        es.resolve_vars(tmp_path, manifest, {"vars": {"HOME": "/other"}, "private": {}}, {"HOME": "/h"})
    es.resolve_vars(tmp_path, manifest, {"vars": {"HOME": "/h"}, "private": {}}, {"HOME": "/h"})   # same value: fine


def test_home_falls_back_to_userprofile(tmp_path):
    values, _ = es.resolve_vars(tmp_path, {"env_vars": ["HOME"]}, {"vars": {}, "private": {}}, {"USERPROFILE": "/u"})
    assert values["HOME"] == "/u"


def test_local_toml_includes_merge_and_conflict(tmp_path):
    (tmp_path / "vars.toml").write_text("[private]\nPROJ_B = 'bbbb'\n", "utf-8")
    (tmp_path / "local.toml").write_text("include = ['vars.toml']\n[vars]\nA = 'aaaa'\n", "utf-8")
    local = es.load_local(tmp_path)
    assert local["private"] == {"PROJ_B": "bbbb"} and local["vars"] == {"A": "aaaa"}
    (tmp_path / "local.toml").write_text("include = ['vars.toml']\n[private]\nPROJ_B = 'other'\n", "utf-8")
    with pytest.raises(es.EnvError, match="twice"):
        es.load_local(tmp_path)
    (tmp_path / "local.toml").write_text("include = ['../vars.toml']\n", "utf-8")
    with pytest.raises(es.EnvError, match=r"\.\."):
        es.load_local(tmp_path)


def test_undefined_manifest_variable_is_listed(ws):
    ws.write_local(store=False)
    ctx = ws.ctx()
    ctx.vars.pop("CODEX_HOME")
    assert es.undefined_vars(ctx) == ["CODEX_HOME"]
