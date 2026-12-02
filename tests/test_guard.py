"""The guard: patterns, private values in every spelling, names, messages, identities, ranges (design: Guard).

Every positive input is assembled from pieces so that this file itself passes the generic guard.
"""
import pytest

from conftest import BS, NOREPLY, PRIVATE_NAME, WIN, es, g

AT = "@"


def scan(text, mode="public", pm=None, message=False):
    return es.scan_text(text, "t", mode, pm, message)


def kinds(found):
    return {f.kind for f in found}


# --- patterns ----------------------------------------------------------------------------------------
def test_email_positive_and_negatives():
    assert kinds(scan("mail me: someone" + AT + "example.org now")) == {"email"}
    for ok in ("user" + AT + "host", "pkg" + AT + "1.2.3", "@pytest.fixture", "a b" + AT + " c"):
        assert not scan(ok)


def test_noreply_is_allowed_only_in_commit_trailers():
    trailer = "Co-Authored-By: Someone <noreply" + AT + "example.org>"
    assert not scan(trailer, message=True)
    assert kinds(scan(trailer, message=False)) == {"email"}                  # not in a file
    assert kinds(scan("see noreply" + AT + "example.org for details", message=True)) == {"email"}   # not a trailer
    assert not scan("Signed-off-by: A <1+a" + AT + "users.noreply.github.com>", message=True)


TOKENS = {
    "github-token": ["ghp_" + "a1" * 20, "github_pat_" + "A" * 30],
    "openai-key": ["sk-" + "x" * 24, "sk-proj-" + "a_b-" * 8],
    "aws-key": ["AKIA" + "A" * 16],
    "google-key": ["AIza" + "a" * 35],
    "slack-token": ["xoxb-" + "1234567890-abcdef"],
    "jwt": ["eyJ" + "a" * 10 + ".eyJ" + "b" * 10 + "." + "c" * 10],
    "private-key": ["-----BEGIN " + "RSA PRIVATE KEY-----"],
}


@pytest.mark.parametrize("kind", sorted(TOKENS))
def test_token_shapes_are_found(kind):
    for sample in TOKENS[kind]:
        assert kind in kinds(scan("value: " + sample)), sample


@pytest.mark.parametrize("text", [
    "ghp_short", "github_pat_short", "sk-short", "risk-assessment-framework-for-teams", "AKIA" + "a" * 16,
    "xox-nothing", "eyJ.eyJ.x", "-----BEGIN " + "CERTIFICATE-----",
])
def test_token_lookalikes_are_not_flagged(text):
    assert not scan(text)


def test_secret_assignments():
    long = "abcd1234" * 3
    assert "secret-assignment" in kinds(scan('api_' + 'key = "' + long + '"'))
    assert "secret-assignment" in kinds(scan('"to' + 'ken": "' + long + '"'))
    assert "secret-assignment" in kinds(scan("pass" + "word: " + long))             # unquoted needs a digit
    assert not scan("to" + "ken = some_function_name_here")                          # unquoted, no digit
    assert not scan("pass" + "word = " + '"' + "$" + "{SECRET_FROM_ENV_VARIABLE}" + '"')   # a placeholder
    assert not scan("api_" + 'key = "short"')


def test_generic_local_paths():
    drive = "Z:" + BS + "work" + BS + "x"
    for sample in (drive, "Z:" + "/work/x", json_esc(drive), "/c/" + "Users/x", "/ho" + "me/alice/x", "/Us" + "ers/bob/x",
                   "/mnt/c/" + "Users/x"):
        assert "local-path" in kinds(scan("cd " + sample)), sample
    for ok in ("https://example.org/a/b", "a/b/c", "see C" + "#", "key:value", "http://host:80/x"):
        assert not scan(ok), ok


def json_esc(s):
    return s.replace(BS, BS + BS)


def test_private_mode_checks_only_tokens_and_emails():
    text = "Z:" + BS + "work and /ho" + "me/alice/x"
    assert not scan(text, mode="private")
    assert kinds(scan("a" + AT + "example.org " + "ghp_" + "a1" * 20, mode="private")) == {"email", "github-token"}


def test_the_guard_has_no_exemptions_a_path_is_always_a_finding():
    lit = "Z:" + BS + "work"
    assert [f.kind for f in scan("see " + lit + " here")] == ["local-path"]
    assert [f.kind for f in scan("see " + lit + BS + "x here")] == ["local-path"]


# --- private values ----------------------------------------------------------------------------------
@pytest.fixture
def pm(ws):
    ws.write_local(vars={"WINROOT": WIN})
    return es.private_matcher(ws.ctx())


def test_private_values_match_in_every_spelling_and_case(pm, ws):
    samples = [PRIVATE_NAME, PRIVATE_NAME.lower(), PRIVATE_NAME.upper(),
               WIN, json_esc(WIN), WIN.replace(BS, "/"), WIN.lower(), json_esc(WIN.lower()),
               WIN.lower().replace(BS, "/"), str(ws.home), str(ws.cfg).upper()]
    for s in samples:
        found = scan("x " + s + " y", pm=pm)
        assert any(f.kind.startswith("private value") for f in found), s
    names = {f.kind for f in scan(PRIVATE_NAME, pm=pm)}
    assert names == {"private value PROJ_A"}                                         # the name, never the value


def test_private_values_are_skipped_in_generic_and_private_mode(ws):
    ws.write_local(vars={"WINROOT": WIN})
    ctx = ws.ctx()
    for mode, generic in (("public", True), ("private", False)):
        assert not es.make_scanner(ctx, mode, generic)(PRIVATE_NAME, "t")
    assert es.make_scanner(ctx, "public", False)(PRIVATE_NAME, "t")


def test_findings_never_print_the_matched_value(ws, capsys):
    (ws.root / "x.txt").write_text("v: " + PRIVATE_NAME + " ghp_" + "a1" * 20 + "\n", "utf-8")
    assert es.main(["--root", str(ws.root), "guard", str(ws.root / "x.txt")], env=ws.env) == 1
    err = capsys.readouterr().err
    assert "private value PROJ_A" in err and PRIVATE_NAME not in err and ("a1" * 20) not in err


# --- inputs: files, names, messages ------------------------------------------------------------------
def test_explicit_files_and_file_names(ws, capsys):
    ctx = ws.ctx()
    scanner = es.make_scanner(ctx, "public", False)
    (ws.root / (PRIVATE_NAME + "-notes.txt")).write_text("clean\n", "utf-8")
    found = es.guard_paths(ws.root, [ws.root / (PRIVATE_NAME + "-notes.txt")], scanner)
    assert any("file name" in f.where and f.kind.startswith("private value") for f in found)
    (ws.root / "ok.txt").write_text("nothing here\n", "utf-8")
    assert es.main(["--root", str(ws.root), "guard", "--generic", str(ws.root / "ok.txt")], env=ws.env) == 0


def test_commit_messages(ws, tmp_path):
    msg = tmp_path / "msg"
    msg.write_text("fix\n\n# comment with " + PRIVATE_NAME + "\nCo-Authored-By: A <noreply" + AT + "example.org>\n", "utf-8")
    assert es.main(["--root", str(ws.root), "guard", "--message-file", str(msg)], env=ws.env) == 0   # '#' lines dropped
    msg.write_text("mention " + PRIVATE_NAME + "\n", "utf-8")
    assert es.main(["--root", str(ws.root), "guard", "--message-file", str(msg)], env=ws.env) == 1
    msg.write_text("write to bob" + AT + "example.org\n", "utf-8")
    assert es.main(["--root", str(ws.root), "guard", "--message-file", str(msg)], env=ws.env) == 1


def test_staged_content_is_scanned_not_the_working_tree(ws):
    f = ws.root / "notes.txt"
    f.write_text("clean\n", "utf-8")
    g(ws.root, "add", "notes.txt")
    f.write_text("leak " + PRIVATE_NAME + "\n", "utf-8")                             # unstaged edit
    assert es.main(["--root", str(ws.root), "guard", "--staged"], env=ws.env) == 0
    g(ws.root, "add", "notes.txt")
    assert es.main(["--root", str(ws.root), "guard", "--staged"], env=ws.env) == 1


def test_all_scans_tracked_files_generically(ws):
    (ws.root / "doc.txt").write_text("path /ho" + "me/alice/x\n", "utf-8")
    g(ws.root, "add", "doc.txt")
    assert es.main(["--root", str(ws.root), "guard", "--all", "--generic"], env=ws.env) == 1
    g(ws.root, "rm", "-q", "-f", "doc.txt")
    assert es.main(["--root", str(ws.root), "guard", "--all", "--generic"], env=ws.env) == 0


def test_guard_needs_a_mode(ws, capsys):
    assert es.main(["--root", str(ws.root), "guard"], env=ws.env) == 2


# --- pre-push: every outgoing commit -----------------------------------------------------------------
def commit_file(ws, name, text, msg="c", env=None):
    (ws.root / name).write_text(text, "utf-8")
    g(ws.root, "add", name)
    g(ws.root, "commit", "-q", "-m", msg)


def test_range_scan_catches_an_earlier_leak_hidden_behind_a_clean_tip(ws):
    base = g(ws.root, "rev-parse", "HEAD")
    commit_file(ws, "one.txt", "clean\n")
    commit_file(ws, "two.txt", "leak " + PRIVATE_NAME + "\n")
    commit_file(ws, "two.txt", "clean now\n")                                       # the tip itself is clean
    ctx = ws.ctx()
    found = es.guard_range(ws.root, base + "..HEAD", es.make_scanner(ctx, "public", False))
    assert any(f.kind == "private value PROJ_A" and f.where.startswith("commit ") for f in found)
    assert es.main(["--root", str(ws.root), "guard", "--range", base + "..HEAD"], env=ws.env) == 1
    assert es.main(["--root", str(ws.root), "guard", "--range", base + "..HEAD", "--generic"], env=ws.env) == 0


def test_range_scan_checks_messages_file_names_and_identities(ws, monkeypatch):
    base = g(ws.root, "rev-parse", "HEAD")
    commit_file(ws, "a.txt", "clean\n", msg="mention " + PRIVATE_NAME)
    commit_file(ws, PRIVATE_NAME + ".txt", "clean\n")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "real.person" + AT + "example.org")
    commit_file(ws, "b.txt", "clean\n")
    found = es.guard_range(ws.root, base + "..HEAD", es.make_scanner(ws.ctx(), "public", True))
    ids = [f for f in found if f.kind == "identity"]
    assert len(ids) == 1
    names = es.guard_range(ws.root, base + "..HEAD", es.make_scanner(ws.ctx(), "public", False))
    assert any("message" in f.where for f in names) and any("file name" in f.where for f in names)


def test_whole_history_range_for_a_first_push(ws):
    commit_file(ws, "x.txt", "leak " + PRIVATE_NAME + "\n")
    commit_file(ws, "x.txt", "clean\n")
    first = g(ws.root, "rev-parse", "HEAD")
    assert es.main(["--root", str(ws.root), "guard", "--range", first], env=ws.env) == 1


def test_new_ref_skips_commits_already_on_a_remote_ref(ws):
    """workspace-env#3: a new branch scans only the commits no remote ref holds; a first push scans everything."""
    commit_file(ws, "x.txt", "leak " + PRIVATE_NAME + "\n")
    commit_file(ws, "x.txt", "clean\n")
    g(ws.root, "update-ref", "refs/remotes/origin/main", "HEAD")                   # already published
    commit_file(ws, "y.txt", "clean too\n")
    tip = g(ws.root, "rev-parse", "HEAD")
    assert es.main(["--root", str(ws.root), "guard", "--range", tip, "--new-ref"], env=ws.env) == 0
    commit_file(ws, "z.txt", "leak " + PRIVATE_NAME + "\n")                       # a new leak is still caught
    tip = g(ws.root, "rev-parse", "HEAD")
    assert es.main(["--root", str(ws.root), "guard", "--range", tip, "--new-ref"], env=ws.env) == 1
    g(ws.root, "update-ref", "-d", "refs/remotes/origin/main")                     # no remote ref: whole history
    commit_file(ws, "z.txt", "clean\n")
    tip = g(ws.root, "rev-parse", "HEAD")
    assert es.main(["--root", str(ws.root), "guard", "--range", tip, "--new-ref"], env=ws.env) == 1


@pytest.mark.parametrize("email,ok", [
    ("1+name" + AT + "users.noreply.github.com", True), ("noreply" + AT + "example.org", True),
    ("name" + AT + "example.org", False), ("name" + AT + "users.noreply.github.com.evil.org", False),
])
def test_identity_rule(email, ok):
    assert es.identity_ok(email) is ok


def test_identity_check_in_a_repository(ws, monkeypatch):
    assert es.check_identity_now(ws.root) is None
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "real" + AT + "example.org")
    assert "noreply" in es.check_identity_now(ws.root)


def test_noreply_constant_is_accepted():
    assert es.identity_ok(NOREPLY)
