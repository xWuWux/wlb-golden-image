"""Testy generatora i walidatora indeksu dokumentacji `ci/docs_index.py` (#502 P4).

Sprawdzają: aktualność indeksu w repo, czerwony `--check` po dodaniu pliku `.md`,
sekcje wg katalogu i względne linki, jawny błąd dla pliku bez nagłówka `# `,
kody wyjścia (0/1/2) oraz deterministyczność i idempotencję generatora.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ci import docs_index  # noqa: E402


def _write_docs(root: Path, docs: dict[str, str]) -> Path:
    for relative_path, content in docs.items():
        path = root / "docs" / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return root


def test_indeks_w_repo_jest_aktualny(capsys):
    assert docs_index.main(["--root", str(REPO_ROOT), "--check"]) == 0
    assert "indeks aktualny" in capsys.readouterr().out


def test_nowy_plik_md_czerwieni_check_i_pokazuje_diff(tmp_path, capsys):
    root = _write_docs(tmp_path, {"a.md": "# A\n"})
    assert docs_index.main(["--root", str(root)]) == 0
    assert docs_index.main(["--root", str(root), "--check"]) == 0
    capsys.readouterr()

    nowy = root / "docs" / "podkatalog" / "nowy.md"
    nowy.parent.mkdir(parents=True)
    nowy.write_text("# Nowy dokument\n", encoding="utf-8")

    assert docs_index.main(["--root", str(root), "--check"]) == 1
    out = capsys.readouterr().out
    assert "nieaktualny" in out
    assert "+++ docs/README.md (oczekiwany)" in out
    assert "+## docs/podkatalog/" in out
    assert "+- [Nowy dokument](podkatalog/nowy.md)" in out


def test_generator_tworzy_sekcje_wg_katalogow_i_linki_wzgledne(tmp_path):
    root = _write_docs(
        tmp_path,
        {
            "z.md": "# Z\n",
            "root.md": "## Podtytuł\n\n# Root\n",
            "adr/b.md": "```sh\n# to nie tytuł\n```\n\n# B\n",
            "proposals/a.md": "# A [test] \\x\n",
        },
    )

    assert docs_index.main(["--root", str(root)]) == 0
    text = (root / "docs" / "README.md").read_text(encoding="utf-8")

    assert text.index("## docs/") < text.index("## docs/adr/") < text.index("## docs/proposals/")
    assert text.index("- [Root](root.md)") < text.index("- [Z](z.md)")
    assert "- [B](adr/b.md)" in text
    assert "- [A \\[test\\] \\\\x](proposals/a.md)" in text
    assert "README.md](README.md)" not in text

    # Deterministycznie i idempotentnie: ponowny zapis nie zmienia bajtów.
    before = (root / "docs" / "README.md").read_bytes()
    assert docs_index.main(["--root", str(root)]) == 0
    assert (root / "docs" / "README.md").read_bytes() == before
    assert docs_index.main(["--root", str(root), "--check"]) == 0


def test_plik_bez_naglowka_jest_bledem_wejscia(tmp_path, capsys):
    root = _write_docs(tmp_path, {"bez-tytulu.md": "tylko tekst\n\n## H2\n"})

    assert docs_index.main(["--root", str(root), "--check"]) == 2
    err = capsys.readouterr().err
    assert "brak nagłówka '# '" in err
    assert "docs/bez-tytulu.md" in err
    assert not (root / "docs" / "README.md").exists()


def test_tytul_z_pierwszego_h1_poza_blokiem_kodu():
    text = "```md\n# w bloku kodu\n```\n\n## H2\n\n#  Prawdziwy tytuł  \n\n# Drugi\n"
    assert docs_index.extract_title(text, "docs/x.md") == "Prawdziwy tytuł"
    with pytest.raises(docs_index.DocsIndexError, match="brak nagłówka"):
        docs_index.extract_title("## tylko H2\n", "docs/x.md")


def test_check_wykrywa_reczna_zmiane_i_brak_readme(tmp_path, capsys):
    root = _write_docs(tmp_path, {"a.md": "# A\n"})
    assert docs_index.main(["--root", str(root)]) == 0
    readme = root / "docs" / "README.md"
    readme.write_text("# ręcznie zmieniony\n", encoding="utf-8")

    assert docs_index.main(["--root", str(root), "--check"]) == 1
    out = capsys.readouterr().out
    assert "--- docs/README.md (obecny)" in out
    assert "+++ docs/README.md (oczekiwany)" in out
    assert "-# ręcznie zmieniony" in out

    readme.unlink()
    assert docs_index.main(["--root", str(root), "--check"]) == 1
    out = capsys.readouterr().out
    assert "brak docs/README.md" in out
    assert "+- [A](a.md)" in out

    assert docs_index.main(["--root", str(root)]) == 0
    assert docs_index.main(["--root", str(root), "--check"]) == 0


def test_brak_katalogu_docs_lub_zlego_rootu_zwraca_2(tmp_path, capsys):
    assert docs_index.main(["--root", str(tmp_path / "nie-ma")]) == 2
    assert "katalog repozytorium nie istnieje" in capsys.readouterr().err

    assert docs_index.main(["--root", str(tmp_path), "--check"]) == 2
    assert "katalog dokumentacji nie istnieje" in capsys.readouterr().err


def test_bledy_odczytu_zapisu_i_nieplik_zwracaja_2(tmp_path, capsys):
    bad_utf8 = tmp_path / "utf8"
    (bad_utf8 / "docs").mkdir(parents=True)
    (bad_utf8 / "docs" / "zle.md").write_bytes(b"\xff\xfe")
    assert docs_index.main(["--root", str(bad_utf8), "--check"]) == 2
    assert "nie można odczytać docs/zle.md" in capsys.readouterr().err

    katalog_md = tmp_path / "katalog-md"
    _write_docs(katalog_md, {"a.md": "# A\n"})
    (katalog_md / "docs" / "katalog.md").mkdir()
    assert docs_index.main(["--root", str(katalog_md), "--check"]) == 2
    assert "nie jest zwykłym plikiem" in capsys.readouterr().err

    zly_zapis = tmp_path / "zly-zapis"
    _write_docs(zly_zapis, {"a.md": "# A\n"})
    (zly_zapis / "docs" / "README.md").mkdir()
    assert docs_index.main(["--root", str(zly_zapis)]) == 2
    assert "nie można zapisać" in capsys.readouterr().err
    assert docs_index.main(["--root", str(zly_zapis), "--check"]) == 2
    assert "nie można odczytać" in capsys.readouterr().err


def test_help_i_nieznany_argument(capsys):
    assert docs_index.main(["--help"]) == 0
    capsys.readouterr()
    assert docs_index.main(["--nieznany"]) == 2
    capsys.readouterr()
