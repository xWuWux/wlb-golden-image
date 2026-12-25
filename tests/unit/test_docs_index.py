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


# --- Recenzja agy (#509): CommonMark, BOM, kodowanie celu linku, symlinki, zapis atomowy ---


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # zagnieżdżony krótszy płotek nie zamyka dłuższego
        ("````md\n```\n# komentarz w bloku kodu\n```\n````\n\n# Prawdziwy tytuł\n", "Prawdziwy tytuł"),
        # ~~~ nie zamyka bloku otwartego przez ```
        ("```\n~~~\n# komentarz\n```\n\n# Prawdziwy tytuł\n", "Prawdziwy tytuł"),
        # płotek z info stringiem nie zamyka bloku
        ("```\n```python\n# komentarz\n```\n\n# Prawdziwy tytuł\n", "Prawdziwy tytuł"),
        # wcięcie 4 spacji to nie płotek (blok kodu wcięty), więc nie otwiera bloku
        ("    ```\n\n# Prawdziwy tytuł\n", "Prawdziwy tytuł"),
        # backtick w info stringu płotka z backticków — to nie płotek
        ("```foo`bar\n\n# Prawdziwy tytuł\n", "Prawdziwy tytuł"),
        # BOM UTF-8 na początku pliku
        ("\ufeff# Tytuł z BOM\n", "Tytuł z BOM"),
        # opcjonalna zamykająca sekwencja ATX jest usuwana, `#1` przyklejone do wyrazu — nie
        ("# Tytuł #\n", "Tytuł"),
        ("# Tytuł ##   \n", "Tytuł"),
        ("# Tytuł #1\n", "Tytuł #1"),
        # do 3 spacji wcięcia nagłówka
        ("   # Wcięty tytuł\n", "Wcięty tytuł"),
        # CRLF w źródle nie zostawia `\r` w tytule
        ("# Tytuł CRLF\r\n\r\ntekst\r\n", "Tytuł CRLF"),
    ],
)
def test_extract_title_zgodnie_z_commonmark(text, expected):
    assert docs_index.extract_title(text, "docs/x.md") == expected


def test_nieskonczony_blok_kodu_ukrywa_naglowek():
    with pytest.raises(docs_index.DocsIndexError, match="brak nagłówka"):
        docs_index.extract_title("```\n# w niezamkniętym bloku\n", "docs/x.md")


def test_cel_linku_jest_kodowany(tmp_path):
    root = _write_docs(tmp_path, {"a (1) #2 100%.md": "# Dziwna nazwa\n"})
    assert docs_index.main(["--root", str(root)]) == 0
    text = (root / "docs" / "README.md").read_text(encoding="utf-8")
    assert "- [Dziwna nazwa](a%20%281%29%20%232%20100%25.md)" in text


def test_pusty_katalog_docs_daje_sam_naglowek(tmp_path):
    (tmp_path / "docs").mkdir()
    assert docs_index.main(["--root", str(tmp_path)]) == 0
    text = (tmp_path / "docs" / "README.md").read_text(encoding="utf-8")
    assert text.startswith("# Indeks dokumentacji WLB\n")
    assert "## docs/" not in text
    assert docs_index.main(["--root", str(tmp_path), "--check"]) == 0


def test_crlf_w_indeksie_jest_rozjazdem(tmp_path, capsys):
    root = _write_docs(tmp_path, {"a.md": "# A\n"})
    assert docs_index.main(["--root", str(root)]) == 0
    readme = root / "docs" / "README.md"
    readme.write_bytes(readme.read_bytes().replace(b"\n", b"\r\n"))
    assert docs_index.main(["--root", str(root), "--check"]) == 1
    capsys.readouterr()


def test_diff_konczy_sie_nowa_linia_gdy_indeks_bez_koncowego_lf(tmp_path, capsys):
    root = _write_docs(tmp_path, {"a.md": "# A\n"})
    (root / "docs" / "README.md").write_text("# stary", encoding="utf-8")
    assert docs_index.main(["--root", str(root), "--check"]) == 1
    out = capsys.readouterr().out
    assert out.endswith("\n")
    assert "-# stary\n" in out


def test_symlink_pliku_md_poza_docs_jest_bledem(tmp_path, capsys):
    root = _write_docs(tmp_path, {"a.md": "# A\n"})
    (root / "secret.md").write_text("# Tajny tytuł\n", encoding="utf-8")
    (root / "docs" / "leak.md").symlink_to(root / "secret.md")
    assert docs_index.main(["--root", str(root), "--check"]) == 2
    err = capsys.readouterr().err
    assert "symlink nie jest dozwolony: docs/leak.md" in err
    assert "Tajny" not in err


def test_symlink_katalogu_pod_docs_jest_bledem(tmp_path, capsys):
    root = _write_docs(tmp_path, {"a.md": "# A\n"})
    (root / "zewn").mkdir()
    (root / "zewn" / "b.md").write_text("# B\n", encoding="utf-8")
    (root / "docs" / "link").symlink_to(root / "zewn", target_is_directory=True)
    assert docs_index.main(["--root", str(root)]) == 2
    assert "symlink nie jest dozwolony: docs/link" in capsys.readouterr().err


def test_symlink_docs_lub_readme_jest_bledem_i_nic_nie_nadpisuje(tmp_path, capsys):
    root = _write_docs(tmp_path, {"a.md": "# A\n"})
    victim = tmp_path / "ofiara.txt"
    victim.write_text("nie ruszać\n", encoding="utf-8")
    (root / "docs" / "README.md").symlink_to(victim)
    assert docs_index.main(["--root", str(root)]) == 2
    assert "symlink nie jest dozwolony: docs/README.md" in capsys.readouterr().err
    assert victim.read_text(encoding="utf-8") == "nie ruszać\n"
    # wiszący symlink README — też błąd, nie "brak pliku"
    (root / "docs" / "README.md").unlink()
    (root / "docs" / "README.md").symlink_to(tmp_path / "nie-istnieje")
    assert docs_index.main(["--root", str(root), "--check"]) == 2
    capsys.readouterr()

    linked = tmp_path / "linked"
    linked.mkdir()
    (linked / "docs").symlink_to(root / "docs", target_is_directory=True)
    assert docs_index.main(["--root", str(linked)]) == 2
    assert "symlink nie jest dozwolony" in capsys.readouterr().err


def test_zapis_atomowy_bez_plikow_tymczasowych_i_z_trybem_0644(tmp_path):
    root = _write_docs(tmp_path, {"a.md": "# A\n"})
    assert docs_index.main(["--root", str(root)]) == 0
    readme = root / "docs" / "README.md"
    assert readme.stat().st_mode & 0o777 == 0o644
    assert not list((root / "docs").glob(".docs_index.*"))


def test_blad_zapisu_atomowego_sprzata_plik_tymczasowy(tmp_path, monkeypatch, capsys):
    root = _write_docs(tmp_path, {"a.md": "# A\n"})

    def _fail_replace(src, dst):
        raise OSError("symulowany błąd replace")

    monkeypatch.setattr(docs_index.os, "replace", _fail_replace)
    assert docs_index.main(["--root", str(root)]) == 2
    assert "nie można zapisać" in capsys.readouterr().err
    assert not list((root / "docs").glob(".docs_index.*"))
    assert not (root / "docs" / "README.md").exists()
