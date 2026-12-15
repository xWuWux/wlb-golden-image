#!/usr/bin/env bash
# Publikacja pakietu wydania do GitLab Release + Generic Package Registry (P1.9, #475).
#
#   ci/gitlab_release.sh [TAG] [KATALOG_WYDANIA] [OBRAZ_QCOW2]
#
# TAG domyślnie z CI_COMMIT_TAG; katalog domyślnie build/release (wynik ci/release.sh).
# Wymaga: CI_JOB_TOKEN (job token własnego projektu; nagłówek JOB-TOKEN), CI_API_V4_URL, CI_PROJECT_ID.
# WLB_RELEASE_DRY_RUN=1      — tylko walidacja pakietu i plan, bez GET/write do API.
# WLB_RELEASE_UPLOAD_QCOW2=1 — opcjonalny upload obrazu .qcow2 (>4 GB) do Generic Package Registry
#                              (domyślnie 0 — do zamknięcia decyzji #12b/#15 i limitu rozmiaru na tanuki).
#                              Metadane + SHA256SUMS + linki Release publikowane są zawsze.
#
# Idempotencja:
#   - Release dla TAG istnieje? GET /releases/$TAG; brak → POST, jest → PATCH/PUT opisu.
#   - plik metadanych w packages/generic/wlb-release/$TAG/ istnieje? GET; brak → PUT upload, jest → skip.
#   - qcow2 (gdy WLB_RELEASE_UPLOAD_QCOW2=1): sprawdza file_sha256 przez API plików pakietu (bez pobierania 4+ GB),
#     porównuje z lokalną sumą .sha256 i wysyła strumieniowo PUT przy braku.
#   - linki Release: istniejący name+URL → skip; brak → POST; inny URL → DELETE + POST.
#   - SHA256SUMS musi obejmować dokładnie wszystkie pliki w KATALOG_WYDANIA i zgadzać się; inaczej fail przed API.
# shellcheck source=ci/common.sh
. "$(dirname "$0")/common.sh"

CURL=${WLB_CURL:-curl}
CURL_CONNECT_TIMEOUT=${WLB_CURL_CONNECT_TIMEOUT:-10}
CURL_MAX_TIME=${WLB_CURL_MAX_TIME:-600}
CURL_UPLOAD_MAX_TIME=${WLB_CURL_UPLOAD_MAX_TIME:-3600}
require "$CURL" jq sha256sum

TAG=${1:-${CI_COMMIT_TAG:-}}
RELEASE_DIR=${2:-${WLB_RELEASE_DIR:-build/release}}
QCOW2_ARG=${3:-${WLB_RELEASE_IMAGE:-}}
UPLOAD_QCOW2=${WLB_RELEASE_UPLOAD_QCOW2:-0}

[[ -n $TAG ]] || die "podaj tag (albo ustaw CI_COMMIT_TAG)"
[[ $TAG =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "tag musi mieć format vX.Y.Z, jest '${TAG}'"
[[ -d $RELEASE_DIR ]] || die "brak katalogu wydania: $RELEASE_DIR"
[[ -s $RELEASE_DIR/SHA256SUMS ]] || die "brak SHA256SUMS w $RELEASE_DIR"
[[ -n ${CI_API_V4_URL:-} ]] || die "brak CI_API_V4_URL"
[[ -n ${CI_PROJECT_ID:-} ]] || die "brak CI_PROJECT_ID"
[[ -n ${CI_JOB_TOKEN:-} ]] || die "brak CI_JOB_TOKEN (job token własnego projektu)"

API=${CI_API_V4_URL%/}
PROJECT=$CI_PROJECT_ID
RELEASE_BASE="$API/projects/$PROJECT/releases"
RELEASE_URL="$RELEASE_BASE/$TAG"
PACKAGE_BASE="$API/projects/$PROJECT/packages/generic/wlb-release/$TAG"
DRY=${WLB_RELEASE_DRY_RUN:-0}
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

http_get() { # http_get URL PLIK — kod HTTP; ciało w PLIK
  local url=$1 out=$2 code
  code=$("$CURL" -sS -L -o "$out" -w '%{http_code}' \
    --connect-timeout "$CURL_CONNECT_TIMEOUT" --max-time "$CURL_MAX_TIME" \
    --header "JOB-TOKEN: $CI_JOB_TOKEN" "$url") ||
    die "curl GET $url"
  printf '%s' "$code"
}

http_write() { # http_write METODA URL [DANE] [PLIK_DO_UPLOADU] [MAX_TIME] — kod HTTP
  local method=$1 url=$2 data=${3:-} upload=${4:-} max_time=${5:-$CURL_MAX_TIME} code
  local args=(-sS -o "$TMP/response.out" -w '%{http_code}' -X "$method"
    --connect-timeout "$CURL_CONNECT_TIMEOUT" --max-time "$max_time"
    --header "JOB-TOKEN: $CI_JOB_TOKEN")
  [[ -n $data ]] && args+=(--header "Content-Type: application/json" --data "$data")
  [[ -n $upload ]] && args+=(--upload-file "$upload")
  code=$("$CURL" "${args[@]}" "$url") || die "curl $method $url"
  printf '%s' "$code"
}

urlencode() { jq -rn --arg v "$1" '$v|@uri'; }

api_body() { # api_body PLIK — pierwsze ~300 znaków odpowiedzi API
  local file=$1
  [[ -s $file ]] || return 0
  head -c 300 "$file" | tr '\n' ' '
}

die_api() { # die_api KOMUNIKAT [PLIK_ODPOWIEDZI]
  local msg=$1 file=${2:-} body=""
  [[ -n $file ]] && body=$(api_body "$file")
  echo "BŁĄD: $msg${body:+ — response: $body}" >&2
  exit 1
}

step "Walidacja pakietu $TAG"
mapfile -t FILES < <(find "$RELEASE_DIR" -maxdepth 1 -type f ! -name 'SHA256SUMS' -printf '%f\n' | sort)
((${#FILES[@]})) || die "brak plików w $RELEASE_DIR (poza SHA256SUMS)"
(cd "$RELEASE_DIR" && sha256sum -c SHA256SUMS) || die "SHA256SUMS niezgodne — publikacja przerwana"
listed=$(awk '{print $2}' "$RELEASE_DIR/SHA256SUMS" | sed 's/^\*//' | sort)
expected=$(printf '%s\n' "${FILES[@]}" | sort)
[[ "$listed" == "$expected" ]] || die "SHA256SUMS nie obejmuje dokładnie wszystkich plików w $RELEASE_DIR"
PUBLISH_FILES=("${FILES[@]}" SHA256SUMS)
LINK_FILES=("${PUBLISH_FILES[@]}")
QCOW2_PATH=""
QCOW2_NAME=""
QCOW2_SUM=""
if [[ $UPLOAD_QCOW2 == 1 ]]; then
  expected_qcow2_name=""
  if [[ -s $RELEASE_DIR/image-release ]]; then
    rel_name=$(sed -n 's/^WLB_IMAGE_NAME=//p' "$RELEASE_DIR/image-release")
    rel_version=$(sed -n 's/^WLB_IMAGE_VERSION=//p' "$RELEASE_DIR/image-release")
    rel_date=$(sed -n 's/^WLB_IMAGE_DATE=//p' "$RELEASE_DIR/image-release")
    [[ -n $rel_name && -n $rel_version && -n $rel_date ]] ||
      die "WLB_RELEASE_UPLOAD_QCOW2=1: niekompletny image-release w $RELEASE_DIR"
    expected_qcow2_name="${rel_name}-${rel_version}-${rel_date}.qcow2"
  fi
  if [[ -n $QCOW2_ARG ]]; then
    QCOW2_PATH=$QCOW2_ARG
  elif [[ -n $expected_qcow2_name ]]; then
    QCOW2_PATH="output/${rel_name}-${rel_version}-${rel_date}/${expected_qcow2_name}"
  else
    die "WLB_RELEASE_UPLOAD_QCOW2=1: podaj ścieżkę obrazu qcow2 (WLB_RELEASE_IMAGE) albo image-release w $RELEASE_DIR"
  fi
  [[ -f $QCOW2_PATH ]] || die "WLB_RELEASE_UPLOAD_QCOW2=1: brak obrazu $QCOW2_PATH"
  QCOW2_NAME=$(basename "$QCOW2_PATH")
  if [[ -n $expected_qcow2_name && $QCOW2_NAME != "$expected_qcow2_name" ]]; then
    die "WLB_RELEASE_UPLOAD_QCOW2=1: obraz '$QCOW2_NAME' nie odpowiada image-release ('$expected_qcow2_name')"
  fi
  qcow2_sum_file=""
  if [[ -s $RELEASE_DIR/${QCOW2_NAME}.sha256 ]]; then
    qcow2_sum_file="$RELEASE_DIR/${QCOW2_NAME}.sha256"
  elif [[ -s ${QCOW2_PATH}.sha256 ]]; then
    qcow2_sum_file="${QCOW2_PATH}.sha256"
  else
    die "WLB_RELEASE_UPLOAD_QCOW2=1: brak pliku sumy ${QCOW2_NAME}.sha256"
  fi
  expected_qcow2_sum=$(awk 'NR==1 {print tolower($1)}' "$qcow2_sum_file")
  [[ $expected_qcow2_sum =~ ^[0-9a-f]{64}$ ]] ||
    die "WLB_RELEASE_UPLOAD_QCOW2=1: nieprawidłowa suma w $qcow2_sum_file"
  QCOW2_SUM=$(sha256sum "$QCOW2_PATH" | awk '{print tolower($1)}')
  [[ $QCOW2_SUM == "$expected_qcow2_sum" ]] ||
    die "WLB_RELEASE_UPLOAD_QCOW2=1: suma $QCOW2_NAME nie zgadza się z $qcow2_sum_file"
  LINK_FILES+=("$QCOW2_NAME")
fi
endstep

if [[ $DRY == 1 ]]; then
  echo "DRY-RUN: Release $TAG; pliki do publikacji:"
  printf '  %s\n' "${PUBLISH_FILES[@]}"
  [[ -n $QCOW2_NAME ]] && echo "  $QCOW2_NAME (opt-in qcow2: $QCOW2_PATH)"
  exit 0
fi

step "Sprawdzenie Release $TAG"
code=$(http_get "$RELEASE_URL" "$TMP/release.json")
case $code in
  200)
    release_exists=1
    echo "Release istnieje — aktualizacja"
    ;;
  404)
    release_exists=0
    echo "Release nie istnieje — utworzenie"
    ;;
  *) die_api "GET $RELEASE_URL: HTTP $code" "$TMP/release.json" ;;
esac
endstep

step "Upload plików"
for f in "${PUBLISH_FILES[@]}"; do
  file_url="$PACKAGE_BASE/$(urlencode "$f")"
  code=$(http_get "$file_url" "$TMP/package.out")
  case $code in
    200)
      local_sum=$(sha256sum "$RELEASE_DIR/$f" | awk '{print $1}')
      remote_sum=$(sha256sum "$TMP/package.out" | awk '{print $1}')
      [[ $local_sum == "$remote_sum" ]] ||
        die "pakiet $f istnieje, ale suma się nie zgadza (local=$local_sum remote=$remote_sum)"
      echo "pakiet istnieje i suma OK: $f"
      ;;
    404)
      code=$(http_write PUT "$file_url" "" "$RELEASE_DIR/$f")
      [[ $code == 201 || $code == 200 ]] || die_api "upload $f: HTTP $code" "$TMP/response.out"
      echo "upload: $f"
      ;;
    *) die_api "GET package $f: HTTP $code" "$TMP/package.out" ;;
  esac
done

if [[ $UPLOAD_QCOW2 == 1 ]]; then
  qcow2_url="$PACKAGE_BASE/$(urlencode "$QCOW2_NAME")"
  remote_qcow2_sum=""
  code=$(http_get "$API/projects/$PROJECT/packages?package_type=generic&package_name=wlb-release&package_version=$(urlencode "$TAG")" "$TMP/packages.json")
  [[ $code == 200 ]] || die_api "GET packages dla $TAG: HTTP $code" "$TMP/packages.json"
  pkg_id=$(jq -r --arg ver "$TAG" 'map(select(.name == "wlb-release" and .version == $ver)) | .[0].id // empty' "$TMP/packages.json")
  if [[ -n $pkg_id ]]; then
    code=$(http_get "$API/projects/$PROJECT/packages/$pkg_id/package_files?per_page=100" "$TMP/package-files.json")
    [[ $code == 200 ]] || die_api "GET package_files $pkg_id: HTTP $code" "$TMP/package-files.json"
    remote_qcow2_sum=$(jq -r --arg name "$QCOW2_NAME" 'map(select(.file_name == $name)) | .[0].file_sha256 // empty' "$TMP/package-files.json")
  fi
  if [[ -n $remote_qcow2_sum ]]; then
    [[ ${remote_qcow2_sum,,} == "$QCOW2_SUM" ]] ||
      die "pakiet $QCOW2_NAME istnieje, ale suma się nie zgadza (local=$QCOW2_SUM remote=$remote_qcow2_sum)"
    echo "pakiet istnieje i suma OK: $QCOW2_NAME"
  else
    code=$(http_write PUT "$qcow2_url" "" "$QCOW2_PATH" "$CURL_UPLOAD_MAX_TIME")
    [[ $code == 201 || $code == 200 ]] || die_api "upload $QCOW2_NAME: HTTP $code" "$TMP/response.out"
    echo "upload: $QCOW2_NAME"
  fi
fi
endstep

files_json=$(printf '%s\n' "${LINK_FILES[@]}" | jq -R -s 'split("\n") | map(select(length > 0))')
links=$(jq -n --argjson files "$files_json" --arg base "$PACKAGE_BASE" \
  '$files | map({name: ., url: ($base + "/" + (.|@uri)), link_type: "package"})')
if [[ -s $RELEASE_DIR/CHANGELOG.md ]]; then
  description=$(cat "$RELEASE_DIR/CHANGELOG.md")
else
  description="Release $TAG"
fi

step "Publikacja Release $TAG"
if ((release_exists == 0)); then
  payload=$(jq -n --arg tag "$TAG" --arg name "$TAG" --arg description "$description" \
    --argjson links "$links" \
    '{name: $name, tag_name: $tag, description: $description, assets: {links: $links}}')
  code=$(http_write POST "$RELEASE_BASE" "$payload")
  case $code in
    201 | 200)
      cp "$TMP/response.out" "$TMP/release.json"
      echo "Release utworzony"
      ;;
    409)
      code=$(http_get "$RELEASE_URL" "$TMP/release.json")
      [[ $code == 200 ]] || die_api "Release istnieje, ale GET: HTTP $code" "$TMP/release.json"
      release_exists=1
      echo "Release już istnieje — aktualizacja"
      ;;
    *) die_api "POST $RELEASE_BASE: HTTP $code" "$TMP/response.out" ;;
  esac
fi

if ((release_exists == 1)); then
  update=$(jq -n --arg name "$TAG" --arg description "$description" \
    '{name: $name, description: $description}')
  code=$(http_write PATCH "$RELEASE_URL" "$update")
  if [[ $code == 405 || $code == 404 ]]; then
    code=$(http_write PUT "$RELEASE_URL" "$update")
  fi
  [[ $code == 200 ]] || die_api "aktualizacja Release: HTTP $code" "$TMP/response.out"

  for f in "${LINK_FILES[@]}"; do
    desired_url="$PACKAGE_BASE/$(urlencode "$f")"
    existing_url=$(jq -r --arg name "$f" '.assets.links[]? | select(.name == $name) | .url' \
      "$TMP/release.json" 2>/dev/null | head -1)
    if [[ -n $existing_url && $existing_url == "$desired_url" ]]; then
      echo "link istnieje: $f"
      continue
    fi
    if [[ -n $existing_url ]]; then
      link_id=$(jq -r --arg name "$f" '.assets.links[]? | select(.name == $name) | .id' \
        "$TMP/release.json" 2>/dev/null | head -1)
      [[ -n $link_id ]] || die "brak id istniejącego linku: $f"
      code=$(http_write DELETE "$RELEASE_URL/assets/links/$link_id")
      [[ $code == 204 || $code == 200 ]] || die_api "DELETE link $f: HTTP $code" "$TMP/response.out"
    fi
    link_payload=$(jq -n --arg name "$f" --arg url "$desired_url" \
      '{name: $name, url: $url, link_type: "package"}')
    code=$(http_write POST "$RELEASE_URL/assets/links" "$link_payload")
    case $code in
      201 | 200) echo "link: $f" ;;
      409) echo "link już istnieje: $f" ;;
      *) die_api "POST link $f: HTTP $code" "$TMP/response.out" ;;
    esac
  done
fi
endstep

echo "Opublikowano Release $TAG: $RELEASE_URL"
