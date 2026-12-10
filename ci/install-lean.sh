#!/usr/bin/env bash
# Pobiera i weryfikuje przypięty toolchain Lean 4 dla Linux x86_64 (etap 4d, #458).
# WSPÓLNE źródło dla GitHub Actions (.github/workflows/ci.yml) i GitLab CI (.gitlab-ci.yml):
# jedna logika pobierania + JEDEN przypięty SHA-256 (formal/lean-linux-x86_64.sha256) — bez duplikatu
# sumy w dwóch plikach i bez pozostawiania ~343 MB archiwum w repo/katalogu roboczym.
#
# Użycie: ci/install-lean.sh [DEST]
#   DEST  katalog docelowy rozpakowania (domyślnie /tmp/wlb-lean); ścieżka względna liczona od
#         korzenia repo; tworzony przez mkdir -p. Na stdout wypisuje WYŁĄCZNIE katalog bin Leana
#         (do dodania na PATH). Cała diagnostyka idzie na stderr.
#
# Zmienne (domyślne w nawiasach):
#   WLB_LEAN_TOOLCHAIN_FILE (formal/lean-toolchain)            plik wersji (leanprover/lean4:vX.Y.Z)
#   WLB_LEAN_SHA_FILE       (formal/lean-linux-x86_64.sha256)  suma do `sha256sum -c`
#   WLB_LEAN_BASE_URL       (https://github.com/leanprover/lean4/releases/download)  baza URL wydań
#
# Kody wyjścia: 0 sukces (+ katalog bin na stdout); 1 błąd pobrania/rozpakowania;
#   2 błąd walidacji (wersja toolchaina, SHA, brak curl/tar/zstd/sha256sum, nieczytelny plik).
set -uo pipefail

die() {
  echo "install-lean: $2" >&2
  exit "$1"
}

repo_root=$(cd "$(dirname "$0")/.." && pwd) || die 2 "nie można ustalić korzenia repo"

abspath() {
  case $1 in
    /*) printf '%s\n' "$1" ;;
    *) printf '%s\n' "$repo_root/$1" ;;
  esac
}

dest=$(abspath "${1:-/tmp/wlb-lean}")
toolchain_file=$(abspath "${WLB_LEAN_TOOLCHAIN_FILE:-formal/lean-toolchain}")
sha_file=$(abspath "${WLB_LEAN_SHA_FILE:-formal/lean-linux-x86_64.sha256}")
base_url=${WLB_LEAN_BASE_URL:-https://github.com/leanprover/lean4/releases/download}

for tool in curl tar zstd sha256sum; do
  command -v "$tool" >/dev/null 2>&1 || die 2 "brak wymaganego narzędzia: $tool"
done

[[ -r $toolchain_file ]] || die 2 "nieczytelny plik toolchaina: $toolchain_file"
[[ -r $sha_file ]] || die 2 "nieczytelny plik SHA: $sha_file"

version=$(sed -n 's#^leanprover/lean4:v##p' "$toolchain_file")
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+(-rc[0-9]+)?$ ]] ||
  die 2 "nieprawidłowa wersja Lean w $toolchain_file: '${version:-<pusta>}'"

tmp=$(mktemp -d) || die 1 "mktemp nieudane"
trap 'rm -rf "$tmp"' EXIT

archive="$tmp/lean-linux.tar.zst"
url="$base_url/v$version/lean-$version-linux.tar.zst"
curl --proto '=https' --fail --location --silent --show-error --retry 2 -o "$archive" "$url" ||
  die 1 "pobranie nieudane: $url"

# sha256sum -c dopasowuje nazwę z pliku sumy (lean-linux.tar.zst) w CWD — stąd cd do katalogu tymczasowego.
(cd "$tmp" && sha256sum -c "$sha_file") >&2 || die 2 "niezgodna suma SHA-256 archiwum Lean"

mkdir -p "$dest" || die 1 "mkdir nieudane: $dest"
tar --zstd -xf "$archive" -C "$dest" || die 1 "rozpakowanie nieudane"

bin="$dest/lean-$version-linux/bin"
[[ -x $bin/lean ]] || die 1 "brak wykonywalnego lean w $bin po rozpakowaniu"
printf '%s\n' "$bin"
