#!/usr/bin/env bats
# ci/gitlab_release.sh: walidacja SHA256SUMS, upload do Generic Package Registry,
# idempotentny Release (POST/PATCH/PUT) i linki. API mockowane przez podstawiony curl.

load helpers

RELEASE_SCRIPT="$REPO_ROOT/ci/gitlab_release.sh"

setup() {
  setup_sandbox
  export WLB_CURL="$STUBS/curl"
  export CI_JOB_TOKEN="test-token"
  unset GITLAB_RELEASE_TOKEN
  export CI_API_V4_URL="http://gitlab.test/api/v4"
  export CI_PROJECT_ID="62"
  export MOCK_DIR="$BATS_TEST_TMPDIR/api"
  unset MOCK_REJECT_PATCH MOCK_RELEASE_HTTP WLB_RELEASE_DRY_RUN WLB_RELEASE_UPLOAD_QCOW2 WLB_RELEASE_IMAGE
  mkdir -p "$MOCK_DIR"
  write_fake_curl

  RELEASE_DIR="$BATS_TEST_TMPDIR/release"
  mkdir -p "$RELEASE_DIR"
  printf 'one\n' >"$RELEASE_DIR/one.txt"
  printf 'two\n' >"$RELEASE_DIR/two.txt"
  printf '# CHANGELOG\n\nTest release.\n' >"$RELEASE_DIR/CHANGELOG.md"
  (cd "$RELEASE_DIR" && sha256sum one.txt two.txt CHANGELOG.md >SHA256SUMS)
}

write_fake_curl() {
  cat >"$STUBS/curl" <<'PY'
#!/usr/bin/env python3
import hashlib
import json
import os
import pathlib
import shutil
import sys

args = sys.argv[1:]
out = None
method = "GET"
data = None
upload = None
url = None
write_fmt = None
i = 0
while i < len(args):
    a = args[i]
    if a == "-o":
        out = args[i + 1]
        i += 2
    elif a == "-w":
        write_fmt = args[i + 1]
        i += 2
    elif a == "-X":
        method = args[i + 1]
        i += 2
    elif a == "--data":
        data = args[i + 1]
        i += 2
    elif a == "--upload-file":
        upload = args[i + 1]
        i += 2
    elif a == "--header":
        i += 2
    elif a in ("--connect-timeout", "--max-time"):
        i += 2
    elif a in ("-sS", "-L", "--fail", "--silent", "--show-error"):
        i += 1
    else:
        url = a
        i += 1

state = pathlib.Path(os.environ["MOCK_DIR"])
release_file = state / "release.json"
package_root = state / "packages"
with open(os.environ["CALLS"], "a", encoding="utf-8") as log:
    log.write(f"{method} {url}\n")

def respond(code, body=""):
    if out:
        pathlib.Path(out).write_text(body, encoding="utf-8")
    if write_fmt and "%{http_code}" in write_fmt:
        print(code)
    elif body:
        print(body)
    sys.exit(0)

if "/packages/generic/" in url and method == "GET":
    rel = url.split("/packages/generic/", 1)[1]
    p = package_root / rel
    if p.is_file():
        respond(200, p.read_text(encoding="utf-8", errors="replace"))
    respond(404, '{"message":"404"}')

if "/packages?" in url and method == "GET":
    pkg_dir = package_root / "wlb-release" / "v1.2.3"
    if pkg_dir.is_dir():
        packages = [
            {"id": 99, "name": "wlb-release-other", "version": "v1.2.3"},
            {"id": 1, "name": "wlb-release", "version": "v1.2.3"},
        ]
        respond(200, json.dumps(packages))
    respond(200, "[]")

if "/packages/1/package_files" in url and method == "GET":
    pkg_dir = package_root / "wlb-release" / "v1.2.3"
    files = []
    if pkg_dir.is_dir():
        for p in sorted(pkg_dir.iterdir()):
            if p.is_file():
                files.append({"file_name": p.name, "file_sha256": hashlib.sha256(p.read_bytes()).hexdigest()})
    respond(200, json.dumps(files))

if "/packages/generic/" in url and method == "PUT" and upload:
    rel = url.split("/packages/generic/", 1)[1]
    p = package_root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(upload, p)
    respond(201, '{"message":"201 Created"}')

if url.endswith("/releases") and method == "POST":
    payload = json.loads(data)
    links = payload.setdefault("assets", {}).setdefault("links", [])
    for idx, link in enumerate(links, 1):
        link["id"] = idx
    release_file.write_text(json.dumps(payload), encoding="utf-8")
    respond(201, json.dumps(payload))

if "/releases/" in url and method == "GET" and "/assets/links" not in url:
    if os.environ.get("MOCK_RELEASE_HTTP") == "500":
        respond(500, '{"message":"boom-500"}')
    if release_file.is_file():
        respond(200, release_file.read_text(encoding="utf-8"))
    respond(404, '{"message":"404"}')

if "/releases/" in url and method in ("PATCH", "PUT") and "/assets/links" not in url:
    if os.environ.get("MOCK_REJECT_PATCH") == "1" and method == "PATCH":
        respond(405, '{"message":"405"}')
    payload = json.loads(data)
    release = json.loads(release_file.read_text(encoding="utf-8"))
    release.update(payload)
    release_file.write_text(json.dumps(release), encoding="utf-8")
    respond(200, json.dumps(release))

if url.endswith("/assets/links") and method == "POST":
    payload = json.loads(data)
    release = json.loads(release_file.read_text(encoding="utf-8"))
    links = release.setdefault("assets", {}).setdefault("links", [])
    if any(link.get("name") == payload.get("name") for link in links):
        respond(409, '{"message":"409 Conflict"}')
    payload["id"] = len(links) + 1
    links.append(payload)
    release_file.write_text(json.dumps(release), encoding="utf-8")
    respond(201, json.dumps(payload))

if "/assets/links/" in url and method == "DELETE":
    link_id = url.rsplit("/", 1)[1]
    release = json.loads(release_file.read_text(encoding="utf-8"))
    links = release.get("assets", {}).get("links", [])
    release["assets"]["links"] = [link for link in links if str(link.get("id")) != link_id]
    release_file.write_text(json.dumps(release), encoding="utf-8")
    respond(204, "")

respond(404, '{"message":"unexpected mock request"}')
PY
  chmod +x "$STUBS/curl"
}

@test "SHA256SUMS niezgodne: fail przed API" {
  printf 'bad\n' >>"$RELEASE_DIR/one.txt"
  run "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -ne 0 ]
  [[ $output == *"SHA256SUMS niezgodne"* ]]
  [ ! -s "$CALLS" ]
}

@test "SHA256SUMS nie obejmuje wszystkich plików: fail przed API" {
  printf 'extra\n' >"$RELEASE_DIR/extra.txt"
  run "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -ne 0 ]
  [[ $output == *"nie obejmuje dokładnie wszystkich plików"* ]]
  [ ! -s "$CALLS" ]
}

@test "pierwszy przebieg: upload plików, POST Release i linki" {
  run "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -eq 0 ]
  [ -f "$MOCK_DIR/release.json" ]
  [ -f "$MOCK_DIR/packages/wlb-release/v1.2.3/one.txt" ]
  [ -f "$MOCK_DIR/packages/wlb-release/v1.2.3/two.txt" ]
  [ -f "$MOCK_DIR/packages/wlb-release/v1.2.3/CHANGELOG.md" ]
  [ -f "$MOCK_DIR/packages/wlb-release/v1.2.3/SHA256SUMS" ]
  jq -e '.tag_name == "v1.2.3"' "$MOCK_DIR/release.json" >/dev/null
  jq -e '.assets.links | length == 4' "$MOCK_DIR/release.json" >/dev/null
  jq -e '.assets.links | map(.name) | index("SHA256SUMS") != null' "$MOCK_DIR/release.json" >/dev/null
  grep -q '^PUT .*packages/generic/wlb-release/v1.2.3/one.txt' "$CALLS"
  grep -q '^POST .*releases$' "$CALLS"
}

@test "drugi przebieg: brak ponownego uploadu i brak duplikatów linków" {
  run "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -eq 0 ]
  uploads_before=$(grep -c '^PUT .*packages/generic/' "$CALLS" || true)
  links_before=$(jq '.assets.links | length' "$MOCK_DIR/release.json")

  run "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -eq 0 ]
  uploads_after=$(grep -c '^PUT .*packages/generic/' "$CALLS" || true)
  links_after=$(jq '.assets.links | length' "$MOCK_DIR/release.json")

  [ "$uploads_after" -eq "$uploads_before" ]
  [ "$links_after" -eq "$links_before" ]
  [[ $output == *"pakiet istnieje"* ]]
  [[ $output == *"link istnieje"* ]]
}

@test "brakujący plik po przerwanym uploadzie jest dosyłany" {
  run "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -eq 0 ]
  rm "$MOCK_DIR/packages/wlb-release/v1.2.3/two.txt"

  run "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -eq 0 ]
  [ -f "$MOCK_DIR/packages/wlb-release/v1.2.3/two.txt" ]
  [ "$(grep -c '^PUT .*packages/generic/wlb-release/v1.2.3/two.txt' "$CALLS")" -eq 2 ]
}

@test "istniejący plik o złej sumie: fail-closed przed PUT" {
  run "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -eq 0 ]
  printf 'corrupted
' >"$MOCK_DIR/packages/wlb-release/v1.2.3/one.txt"

  run "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -ne 0 ]
  [[ $output == *"suma się nie zgadza"* ]]
  [ "$(grep -c '^PUT .*packages/generic/wlb-release/v1.2.3/one.txt' "$CALLS")" -eq 1 ]
}

@test "zmiana URL linku: DELETE + POST" {
  run "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -eq 0 ]
  jq '.assets.links |= map(if .name == "one.txt" then .url = "http://wrong.example/one.txt" else . end)' \
    "$MOCK_DIR/release.json" >"$MOCK_DIR/release.tmp"
  mv "$MOCK_DIR/release.tmp" "$MOCK_DIR/release.json"

  run "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -eq 0 ]
  grep -q '^DELETE .*assets/links/' "$CALLS"
  grep -q '^POST .*assets/links' "$CALLS"
  jq -e '.assets.links[] | select(.name == "one.txt") | .url == "http://gitlab.test/api/v4/projects/62/packages/generic/wlb-release/v1.2.3/one.txt"' \
    "$MOCK_DIR/release.json" >/dev/null
}

@test "błąd API: response body w stderr" {
  export MOCK_RELEASE_HTTP=500
  run "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -ne 0 ]
  [[ $output == *"boom-500"* ]]
}

@test "PATCH odrzucony: fallback na PUT" {
  run "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -eq 0 ]

  export MOCK_REJECT_PATCH=1
  run "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -eq 0 ]
  grep -q '^PATCH .*releases/v1.2.3$' "$CALLS"
  grep -q '^PUT .*releases/v1.2.3$' "$CALLS"
}

@test "WLB_RELEASE_DRY_RUN=1: walidacja bez API" {
  export WLB_RELEASE_DRY_RUN=1
  run "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -eq 0 ]
  [[ $output == *"DRY-RUN"* ]]
  [ ! -f "$MOCK_DIR/release.json" ]
  [ ! -s "$CALLS" ]
}

@test "WLB_RELEASE_UPLOAD_QCOW2=1: upload qcow2 i link w Release bez pobierania GET na plik" {
  local img="$BATS_TEST_TMPDIR/wlb-general-1.2.3-20261215.qcow2"
  printf 'fake-qcow2-payload\n' >"$img"
  (cd "$BATS_TEST_TMPDIR" && sha256sum "wlb-general-1.2.3-20261215.qcow2" >"$RELEASE_DIR/wlb-general-1.2.3-20261215.qcow2.sha256")
  (cd "$RELEASE_DIR" && sha256sum one.txt two.txt CHANGELOG.md wlb-general-1.2.3-20261215.qcow2.sha256 >SHA256SUMS)

  run env WLB_RELEASE_UPLOAD_QCOW2=1 WLB_RELEASE_IMAGE="$img" "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -eq 0 ]
  [ -f "$MOCK_DIR/packages/wlb-release/v1.2.3/wlb-general-1.2.3-20261215.qcow2" ]
  jq -e '.assets.links | map(.name) | index("wlb-general-1.2.3-20261215.qcow2") != null' "$MOCK_DIR/release.json" >/dev/null
  # Drugi przebieg: idempotentny — sprawdza package_files bez GET na duży plik i bez drugiego PUT
  run env WLB_RELEASE_UPLOAD_QCOW2=1 WLB_RELEASE_IMAGE="$img" "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -eq 0 ]
  [[ $output == *"pakiet istnieje i suma OK: wlb-general-1.2.3-20261215.qcow2"* ]]
  [ "$(grep -c '^PUT .*wlb-general-1\.2\.3-20261215\.qcow2$' "$CALLS")" -eq 1 ]
  refute grep -q '^GET .*packages/generic/.*\.qcow2$' "$CALLS"
}

@test "WLB_RELEASE_UPLOAD_QCOW2=1: brak qcow2 lub zła suma przerywa przed API" {
  run env WLB_RELEASE_UPLOAD_QCOW2=1 WLB_RELEASE_IMAGE="$BATS_TEST_TMPDIR/missing.qcow2" \
    "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -ne 0 ]
  [[ $output == *"brak obrazu"* ]]
  [ ! -s "$CALLS" ]

  local img="$BATS_TEST_TMPDIR/bad.qcow2"
  printf 'real\n' >"$img"
  printf '0000000000000000000000000000000000000000000000000000000000000000  bad.qcow2\n' >"${img}.sha256"
  run env WLB_RELEASE_UPLOAD_QCOW2=1 WLB_RELEASE_IMAGE="$img" "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -ne 0 ]
  [[ $output == *"suma bad.qcow2 nie zgadza się"* ]]
  [ ! -s "$CALLS" ]
}

@test "WLB_RELEASE_UPLOAD_QCOW2=1: odrzuca obraz niezgodny z image-release i ignoruje inne paczki o tej samej wersji" {
  cat >"$RELEASE_DIR/image-release" <<'EOF'
WLB_IMAGE_NAME=wlb-general
WLB_IMAGE_VERSION=1.2.3
WLB_IMAGE_DATE=20261215
EOF
  local img="$BATS_TEST_TMPDIR/wlb-general-1.2.3-20261215.qcow2"
  local wrong="$BATS_TEST_TMPDIR/other-1.2.3-20261215.qcow2"
  printf 'ok-qcow2\n' >"$img"
  printf 'wrong-qcow2\n' >"$wrong"
  (cd "$BATS_TEST_TMPDIR" && sha256sum "wlb-general-1.2.3-20261215.qcow2" >"$RELEASE_DIR/wlb-general-1.2.3-20261215.qcow2.sha256")
  (cd "$BATS_TEST_TMPDIR" && sha256sum "other-1.2.3-20261215.qcow2" >"${wrong}.sha256")
  (cd "$RELEASE_DIR" && sha256sum one.txt two.txt CHANGELOG.md image-release wlb-general-1.2.3-20261215.qcow2.sha256 >SHA256SUMS)

  # F2: jawny obraz niezgodny z image-release -> fail przed API
  run env WLB_RELEASE_UPLOAD_QCOW2=1 WLB_RELEASE_IMAGE="$wrong" "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -ne 0 ]
  [[ $output == *"nie odpowiada image-release"* ]]
  [ ! -s "$CALLS" ]

  # F1: mock zwraca wlb-release-other (id=99) przed wlb-release (id=1); drugi przebieg musi sprawdzić id=1
  run env WLB_RELEASE_UPLOAD_QCOW2=1 WLB_RELEASE_IMAGE="$img" "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -eq 0 ]
  run env WLB_RELEASE_UPLOAD_QCOW2=1 WLB_RELEASE_IMAGE="$img" "$RELEASE_SCRIPT" v1.2.3 "$RELEASE_DIR"
  [ "$status" -eq 0 ]
  [[ $output == *"pakiet istnieje i suma OK: wlb-general-1.2.3-20261215.qcow2"* ]]
  grep -q '^GET .*/packages/1/package_files' "$CALLS"
  refute grep -q '^GET .*/packages/99/package_files' "$CALLS"
}
