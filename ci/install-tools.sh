#!/usr/bin/env bash
# Instaluje przypięte wersje narzędzi CI do $TOOLS_DIR (domyślnie .tools/) — bez sudo.
#
#   ci/install-tools.sh [lint] [unit] [security] [e2e] [flaky] [cloud]   # bez argumentów: lint unit security
#
# kcov (pokrycie testów powłoki) instaluje osobno CI (apt) — lokalnie: sudo apt install kcov.
set -euo pipefail
# shellcheck source=ci/common.sh
. "$(dirname "$0")/common.sh"

SHELLCHECK_VERSION=0.11.0
SHELLCHECK_SHA256=8c3be12b05d5c177a04c29e3c78ce89ac86f1595681cab149b65b97c4e227198
SHFMT_VERSION=3.14.1
SHFMT_SHA256=76e77641faa025814b77f153b29796b8e6fa2fca03e0c76a691608b86c7ea7bf
GITLEAKS_VERSION=8.30.1
GITLEAKS_SHA256=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
OSV_SCANNER_VERSION=2.6.0
OSV_SCANNER_SHA256=ca69b3d3cd08f889a49dc0a383122f71cc528b83803671df5fd874d97485b108
ACTIONLINT_VERSION=1.7.12
ACTIONLINT_SHA256=8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8
BATS_VERSION=1.13.0
PACKER_VERSION=1.16.1
PACKER_SHA256=af38a9e93e4ed1b9ca68206ae969c64c300c82a3dde46a780dfa629f0867f651
# Etap 6c (#497): CLI Pulumi w wersji SDK z pulumi/cloud/pyproject.toml oraz uv (środowisko programu
# Pulumi z pulumi/cloud/uv.lock). Sumy z oficjalnych plików checksum wydań, zweryfikowane lokalnie.
PULUMI_VERSION=3.282.0
PULUMI_SHA256=6168fab330f12ffc33db930d171a83f85059d959ad20c9931a4d14755c4f3f3b
UV_VERSION=0.13.7
UV_SHA256=c5221ff41b7892bfc223543883600125f6a47fe845093e0f5bdff4f359196d83

mkdir -p "$TOOLS_DIR/bin"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

# download URL SHA256 PLIK — ponawia także przy przejściowych błędach serwera (np. HTTP 504)
download() {
  curl -fsSL --retry 5 --retry-all-errors --retry-delay 5 -o "$3" "$1"
  echo "$2  $3" | sha256sum -c --quiet - || {
    echo "Suma kontrolna się nie zgadza: $1"
    exit 1
  }
}

# apt_install PAKIET... — instaluje pakiety jako root albo przez sudo -n (fail-closed).
apt_install() {
  if [[ $(id -u) -eq 0 ]]; then
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "$@"
  elif sudo -n true 2>/dev/null; then
    sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "$@"
  else
    echo "BŁĄD: instalacja pakietów ($*) wymaga uprawnień root lub sudo -n" >&2
    return 1
  fi
}

# PyPI bywa chwilowo niedostępny: domyślne 5 prób po 15 s nie wystarcza na kilkuminutową przerwę
PIP_OPTS=(-q --retries 10 --timeout 60)

pip_install() { # pip_install VENV ARGUMENTY... — błąd sieci oznaczony jako awaria infrastruktury
  local log=$TMP/pip-$1.log
  if ! "$TOOLS_DIR/$1/bin/pip" install "${PIP_OPTS[@]}" "${@:2}" 2>&1 | tee "$log"; then
    # "from versions: none" po timeoutach = PyPI nie odpowiadał, a nie brak wersji w indeksie
    if grep -qE 'Read timed out|ConnectTimeout|ConnectionError|Max retries exceeded|Temporary failure in name resolution' "$log"; then
      ci_annotate error "INFRA: PyPI niedostępny" "Instalacja narzędzi ($1) przerwana przez błędy sieci po ${PIP_OPTS[2]} próbach"
    fi
    exit 1
  fi
}

venv() { # venv NAZWA PLIK_WYMAGAŃ
  # Sprawdzamy, czy python3 venv REALNIE działa, nie tylko czy istnieje: po aktualizacji Pythona
  # na runnerze dowiązania w zcache'owanym .tools/<venv> wskazują na nieobecny interpreter, a pip
  # (shebang -> bin/python3) wtedy pada. Zepsuty/niekompletny venv odtwarzamy.
  if ! "$TOOLS_DIR/$1/bin/python3" -c '' 2>/dev/null; then
    rm -rf "${TOOLS_DIR:?}/${1:?}"
    python3 -m venv "$TOOLS_DIR/$1"
  fi
  pip_install "$1" --upgrade pip
  # --require-hashes: plik to zahashowany lock (ci/requirements-*.txt z ci/lock-requirements.sh);
  # każda niezgodna suma pobranego pakietu = twardy błąd instalacji (kontrola supply-chain, IMG-008 5b).
  pip_install "$1" --require-hashes -r "$2"
}

install_lint() {
  if [[ ! -x $TOOLS_DIR/bin/shellcheck ]]; then
    download "https://github.com/koalaman/shellcheck/releases/download/v$SHELLCHECK_VERSION/shellcheck-v$SHELLCHECK_VERSION.linux.x86_64.tar.xz" \
      "$SHELLCHECK_SHA256" "$TMP/shellcheck.tar.xz"
    tar -xJf "$TMP/shellcheck.tar.xz" -C "$TOOLS_DIR/bin" --strip-components=1 "shellcheck-v$SHELLCHECK_VERSION/shellcheck"
  fi
  if [[ ! -x $TOOLS_DIR/bin/shfmt ]]; then
    download "https://github.com/mvdan/sh/releases/download/v$SHFMT_VERSION/shfmt_v${SHFMT_VERSION}_linux_amd64" \
      "$SHFMT_SHA256" "$TOOLS_DIR/bin/shfmt"
    chmod +x "$TOOLS_DIR/bin/shfmt"
  fi
  if [[ ! -x $TOOLS_DIR/bin/gitleaks ]]; then
    download "https://github.com/gitleaks/gitleaks/releases/download/v$GITLEAKS_VERSION/gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz" \
      "$GITLEAKS_SHA256" "$TMP/gitleaks.tar.gz"
    tar -xzf "$TMP/gitleaks.tar.gz" -C "$TOOLS_DIR/bin" gitleaks
  fi
  if [[ ! -x $TOOLS_DIR/bin/actionlint ]]; then
    download "https://github.com/rhysd/actionlint/releases/download/v$ACTIONLINT_VERSION/actionlint_${ACTIONLINT_VERSION}_linux_amd64.tar.gz" \
      "$ACTIONLINT_SHA256" "$TMP/actionlint.tar.gz"
    tar -xzf "$TMP/actionlint.tar.gz" -C "$TOOLS_DIR/bin" actionlint
  fi
  if [[ ! -x $TOOLS_DIR/bin/packer ]]; then
    download "https://releases.hashicorp.com/packer/$PACKER_VERSION/packer_${PACKER_VERSION}_linux_amd64.zip" \
      "$PACKER_SHA256" "$TMP/packer.zip"
    python3 -c 'import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extract("packer", sys.argv[2])' "$TMP/packer.zip" "$TOOLS_DIR/bin"
    chmod +x "$TOOLS_DIR/bin/packer"
  fi
  venv venv-lint ci/requirements-lint.txt
}

install_unit() {
  [[ -x $TOOLS_DIR/bats/bin/bats ]] ||
    git clone -q --depth 1 --branch "v$BATS_VERSION" https://github.com/bats-core/bats-core.git "$TOOLS_DIR/bats"
  venv venv-unit ci/requirements-unit.txt
}

install_security() {
  if [[ ! -x $TOOLS_DIR/bin/osv-scanner ]]; then
    download "https://github.com/google/osv-scanner/releases/download/v$OSV_SCANNER_VERSION/osv-scanner_linux_amd64" \
      "$OSV_SCANNER_SHA256" "$TOOLS_DIR/bin/osv-scanner"
    chmod +x "$TOOLS_DIR/bin/osv-scanner"
  fi
  # oscap: skan OVAL Canonical (USN) obrazu w etapie 5 (#3) — pakiet systemowy, bez gotowej binarki.
  command -v oscap >/dev/null || apt_install openscap-utils
  venv venv-security ci/requirements-security.txt
}

install_e2e() {
  # Playwright + Chromium w warstwie TESTOWEJ runnera (#206); obraz badacza ich nie zawiera.
  # Nie domyślna grupa: `make tools` nie ściąga ~150 MB przeglądarki bez potrzeby.
  venv venv-e2e ci/requirements-e2e.txt
  # --with-deps wewnątrz Playwrighta woła `sudo apt-get`, gdy proces nie działa jako root.
  # Nie owijamy tego w apt_install na ślepo — bez root i sudo -n przerywamy czytelnie przed startem.
  if [[ $(id -u) -ne 0 ]] && ! sudo -n true 2>/dev/null; then
    echo "BŁĄD: playwright install --with-deps wymaga uprawnień root lub sudo -n" >&2
    return 1
  fi
  "$TOOLS_DIR/venv-e2e/bin/python" -m playwright install --with-deps chromium
  # #277: zaufanie do testowego CA Huba (WLB_E2E_CA) wpisujemy do tymczasowego NSS DB Chromium.
  # Bez certutil (libnss3-tools) test pulpitu kończy się ERROR — świadomie, żeby nie maskować
  # problemu TLS flagą --ignore-certificate-errors.
  command -v certutil >/dev/null || apt_install libnss3-tools
}

install_flaky() {
  # Lane NIEBRAMKUJĄCY detekcji niestabilności (#349): to samo co unit + pytest-randomly/repeat.
  # Osobny venv, bo pytest-randomly tasowałby też bramkę etapu 4, gdyby trafił do venv-unit.
  [[ -x $TOOLS_DIR/bats/bin/bats ]] ||
    git clone -q --depth 1 --branch "v$BATS_VERSION" https://github.com/bats-core/bats-core.git "$TOOLS_DIR/bats"
  venv venv-flaky ci/requirements-flaky.txt
}

install_cloud() {
  # Etap 6c (#497, report-only): pulumi + wtyczki językowe w .tools/pulumi, linki w .tools/bin (PATH z common.sh).
  if [[ ! -x $TOOLS_DIR/pulumi/pulumi ]]; then
    download "https://github.com/pulumi/pulumi/releases/download/v$PULUMI_VERSION/pulumi-v$PULUMI_VERSION-linux-x64.tar.gz" \
      "$PULUMI_SHA256" "$TMP/pulumi.tar.gz"
    tar -xzf "$TMP/pulumi.tar.gz" -C "$TOOLS_DIR"
  fi
  local bin
  for bin in "$TOOLS_DIR"/pulumi/*; do ln -sf "$bin" "$TOOLS_DIR/bin/${bin##*/}"; done
  if [[ ! -x $TOOLS_DIR/bin/uv ]]; then
    download "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-x86_64-unknown-linux-gnu.tar.gz" \
      "$UV_SHA256" "$TMP/uv.tar.gz"
    tar -xzf "$TMP/uv.tar.gz" -C "$TMP"
    install -m 0755 "$TMP/uv-x86_64-unknown-linux-gnu/uv" "$TOOLS_DIR/bin/uv"
  fi
}

groups=("$@")
((${#groups[@]})) || groups=(lint unit security)
for g in "${groups[@]}"; do
  case $g in
    lint | unit | security | e2e | flaky | cloud) "install_$g" ;;
    *)
      echo "Nieznana grupa: $g (lint | unit | security | e2e | flaky | cloud)"
      exit 2
      ;;
  esac
  echo "Zainstalowano: $g"
done
