"""Testy kontroli użycia zmiennych konfiguracyjnych Ansible/Packer (`ci/config_vars.py`)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import config_vars as cv

REPO_ROOT = Path(__file__).resolve().parents[2]


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_strip_comments_preserves_quotes_and_lines():
    yaml_text = (
        "# komentarz\n"
        'url: "https://example.com#anchor" # ogon\n'
        "color: '#ff0000' # kolor\n"
        "{# wieloliniowy\n"
        "   komentarz jinja #}\n"
        "key: val\n"
    )
    cleaned = cv.strip_comments(yaml_text, "ansible/group_vars/all.yml")
    lines = cleaned.splitlines()
    assert len(lines) == 6
    assert lines[0] == ""
    assert "https://example.com#anchor" in lines[1]
    assert "ogon" not in lines[1]
    assert "'#ff0000'" in lines[2]
    assert "kolor" not in lines[2]
    assert "komentarz jinja" not in cleaned
    assert lines[5] == "key: val"


def test_strip_comments_hcl_block_and_line():
    hcl = (
        "/* blokowy\n"
        "   var.dead */\n"
        "// var.also_dead\n"
        "# var.hash_dead\n"
        'val = "http://host//path" // trailing\n'
        "ok = var.live\n"
        "doc = <<EOF\n"
        "  # var.in_heredoc\n"
        "EOF\n"
    )
    cleaned = cv.strip_comments(hcl, "packer/test.pkr.hcl")
    assert "var.dead" not in cleaned
    assert "var.also_dead" not in cleaned
    assert "var.hash_dead" not in cleaned
    assert "trailing" not in cleaned
    assert '"http://host//path"' in cleaned
    assert "var.live" in cleaned
    assert "var.in_heredoc" in cleaned


def test_strip_comments_shell_preserves_param_expansion_and_heredoc():
    sh = (
        "#!/usr/bin/env bash\n"
        "len=${#arr[@]} # real comment\n"
        "trimmed=${var#prefix}\n"
        "echo $foo#notcomment $?\n"
        "cat <<'SQL'\n"
        "# w heredoc zostaje var_in_sql\n"
        "SQL\n"
        "#}# nie zamyka nieistniejacego jinja\n"
        "echo after_var\n"
    )
    cleaned = cv.strip_comments(sh, "ansible/roles/demo/files/run-tool")
    assert "len=${#arr[@]}" in cleaned
    assert "real comment" not in cleaned
    assert "trimmed=${var#prefix}" in cleaned
    assert "$foo#notcomment" in cleaned
    assert "var_in_sql" in cleaned
    assert "after_var" in cleaned


def test_strip_comments_python_preserves_strings():
    py = 'x = "# nie komentarz"\ny = """wieloliniowy\n# dalej string\n"""  # prawdziwy komentarz\n'
    cleaned = cv.strip_comments(py, "ci/sample.py")
    assert "# nie komentarz" in cleaned
    assert "# dalej string" in cleaned
    assert "prawdziwy komentarz" not in cleaned


def test_duplicate_definition_and_docs_mention_are_not_usage(tmp_path: Path):
    _write(tmp_path, "ansible/group_vars/all.yml", "dead_dup: 1\ndead_doc: 2\n")
    _write(tmp_path, "ansible/roles/x/defaults/main.yml", "dead_dup: 9\n")
    _write(tmp_path, "ansible/README.md", "Opis zmiennej dead_doc w dokumentacji.\n")

    findings, total = cv.check(tmp_path)
    assert total == 3
    pairs = {(f.var.path, f.var.name, f.status) for f in findings}
    assert ("ansible/group_vars/all.yml", "dead_dup", "duplicate") in pairs
    assert ("ansible/roles/x/defaults/main.yml", "dead_dup", "duplicate") in pairs
    assert ("ansible/group_vars/all.yml", "dead_dup", "unused") in pairs
    assert ("ansible/roles/x/defaults/main.yml", "dead_dup", "unused") in pairs
    assert ("ansible/group_vars/all.yml", "dead_doc", "unused") in pairs


def test_quoted_yaml_key_is_unused_not_self_only(tmp_path: Path):
    _write(tmp_path, "ansible/group_vars/all.yml", "\"dead_quoted\": 1\n'dead_single': 2\n")
    findings, total = cv.check(tmp_path)
    assert total == 2
    assert [(f.var.name, f.status) for f in findings] == [
        ("dead_quoted", "unused"),
        ("dead_single", "unused"),
    ]


def test_invalid_yaml_returns_rc2_without_traceback(tmp_path: Path, capsys):
    _write(tmp_path, "ansible/group_vars/all.yml", "bad: [unclosed\n")
    assert cv.main(["--root", str(tmp_path)]) == 2
    err = capsys.readouterr().err
    assert "błąd składni YAML" in err


def test_ansible_statuses_commented_self_only_non_prod_and_used(tmp_path: Path):
    _write(
        tmp_path,
        "ansible/group_vars/all.yml",
        (
            "used_var: 1\n"
            "helper_base: /opt\n"
            'derived_var: "{{ helper_base }}/app"\n'
            "commented_only: 2\n"
            "test_only_var: 3\n"
            "dead_var: 4\n"
        ),
    )
    _write(
        tmp_path,
        "ansible/roles/demo/tasks/main.yml",
        (
            "# commented_only: tu tylko w komentarzu\n"
            "- debug:\n"
            '    msg: "{{ used_var }} {{ derived_var }}"\n'
            "  # {# commented_only #}\n"
        ),
    )
    _write(tmp_path, "tests/unit/test_demo.py", "X = 'test_only_var'\n")

    findings_default, total = cv.check(tmp_path)
    assert total == 6
    by_name = {f.var.name: f.status for f in findings_default}
    assert by_name == {
        "commented_only": "unused",
        "dead_var": "unused",
        "test_only_var": "only_non_prod",
    }

    findings_all, _ = cv.check(tmp_path, include_self_only=True)
    assert {f.var.name: f.status for f in findings_all}["helper_base"] == "self_only"


def test_ansible_role_defaults_and_vars_discovered(tmp_path: Path):
    _write(tmp_path, "ansible/roles/r/defaults/main.yml", "r_default_dead: 1\n")
    _write(tmp_path, "ansible/roles/r/vars/main.yml", "r_var_used: 2\n")
    _write(tmp_path, "ansible/roles/r/tasks/main.yml", '- debug: { msg: "{{ r_var_used }}" }\n')
    findings, total = cv.check(tmp_path)
    assert total == 2
    assert [(f.var.name, f.var.path, f.var.line) for f in findings] == [
        ("r_default_dead", "ansible/roles/r/defaults/main.yml", 1)
    ]


def test_packer_variables_require_var_dot_name_outside_comments(tmp_path: Path):
    _write(
        tmp_path,
        "packer/main.pkr.hcl",
        (
            'variable "live_var" { default = "a" }\n'
            'variable "commented_var" { default = "b" }\n'
            'variable "name_only_in_ci" { default = "c" }\n'
            "# var.commented_var\n"
            "/* var.commented_var */\n"
            "locals { x = var.live_var }\n"
        ),
    )
    _write(tmp_path, "ci/build.sh", "packer build -var name_only_in_ci=1 packer/\n")
    findings, total = cv.check(tmp_path)
    assert total == 3
    assert [f.var.name for f in findings] == ["commented_var", "name_only_in_ci"]


def test_parse_diff_added_lines_ignores_deleted_file_and_deletions():
    diff = (
        "diff --git a/ansible/group_vars/old.yml b/ansible/group_vars/old.yml\n"
        "--- a/ansible/group_vars/old.yml\n"
        "+++ /dev/null\n"
        "@@ -1,2 +0,0 @@\n"
        "-foo: 1\n"
        "diff --git a/ansible/group_vars/all.yml b/ansible/group_vars/all.yml\n"
        "--- a/ansible/group_vars/all.yml\n"
        "+++ b/ansible/group_vars/all.yml\n"
        "@@ -10,0 +11,2 @@\n"
        "+new_a: 1\n"
        "+new_b: 2\n"
        "@@ -20 +22,0 @@\n"
        "-removed: 3\n"
    )
    assert cv.parse_diff_added_lines(diff) == {"ansible/group_vars/all.yml": {11, 12}}


def _git(cwd: Path, *args: str) -> str:
    git = shutil.which("git") or "/usr/bin/git"
    return subprocess.run(  # noqa: S603
        [git, "-C", str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def test_cli_report_gate_and_gate_new(tmp_path: Path, capsys):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "t@example.invalid")
    _git(tmp_path, "config", "user.name", "Test")

    _write(tmp_path, "ansible/group_vars/all.yml", "old_dead: 1\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "base")
    base_sha = _git(tmp_path, "rev-parse", "HEAD")

    # Raport i --gate-new bez nowych trafień -> rc=0; --gate -> rc=1
    assert cv.main(["--root", str(tmp_path), "--diff-base", base_sha, "--gate-new"]) == 0
    assert "config_vars: sprawdzono 1 zmiennych" in capsys.readouterr().out
    assert cv.main(["--root", str(tmp_path), "--gate"]) == 1
    capsys.readouterr()

    # Dodanie nowej nieużywanej zmiennej -> --gate-new zwraca 1
    _write(tmp_path, "ansible/group_vars/all.yml", "old_dead: 1\nnew_dead: 2\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "add dead")
    assert cv.main(["--root", str(tmp_path), "--diff-base", base_sha]) == 0
    out = capsys.readouterr().out
    assert "[istniejąca] ansible/group_vars/all.yml:1: ansible 'old_dead'" in out
    assert "[NOWA/ZMIENIONA w diff] ansible/group_vars/all.yml:2: ansible 'new_dead'" in out
    assert cv.main(["--root", str(tmp_path), "--diff-base", base_sha, "--gate-new"]) == 1
    capsys.readouterr()

    # Nieosiągalna baza diffu w trybie raportowym -> ostrzeżenie + rc=0; z --gate-new -> rc=2 (fail-closed)
    assert cv.main(["--root", str(tmp_path), "--diff-base", "nonexistent-ref"]) == 0
    captured = capsys.readouterr()
    assert "niedostępna" in captured.err
    assert "config_vars:" in captured.out
    assert cv.main(["--root", str(tmp_path), "--diff-base", "nonexistent-ref", "--gate-new"]) == 2
    assert cv.main(["--root", str(tmp_path), "--gate-new"]) == 2
    capsys.readouterr()


def test_real_repo_runs_cleanly_in_report_mode():
    rc = cv.main(["--root", str(REPO_ROOT)])
    assert rc == 0
    findings, total = cv.check(REPO_ROOT)
    assert total >= 90
    assert all(f.status in ("unused", "only_non_prod") for f in findings)
