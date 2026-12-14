#!/usr/bin/env bash
# Publikacja pakietu wydania do GitLab Release + Generic Package Registry (P1.9, #475).
#
#   ci/gitlab_release.sh [TAG] [KATALOG_WYDANIA]
#
# TAG domyślnie z CI_COMMIT_TAG; katalog domyślnie build/release (wynik ci/release.sh).
# Wymaga: GITLAB_RELEASE_TOKEN (project access token, scope api), CI_API_V4_URL, CI_PROJECT_ID.
# WLB_RELEASE_DRY_RUN=1 — tylko walidacja pakietu i plan, bez GET/write do API.
#
# Idempotencja:
#   - Release dla TAG istnieje? GET /releases/$TAG; brak → POST, jest → PATCH/PUT opisu.
#   - plik w packages/generic/wlb-release/$TAG/ istnieje? GET; brak → PUT upload, jest → skip.
#   - linki Release: istniejący name+URL → skip; brak → POST; inny URL → DELETE + POST.
#   - SHA256SUMS musi obejmować dokładnie wszystkie pliki i zgadzać się; inaczej fail przed API.
#
# qcow2 nie jest publikowany — to magazyn obrazu (#12b).
# shellcheck source=ci/common.sh
. "$(dirname "$0")/common.sh"

CURL=${WLB_CURL:-curl}
CURL_CONNECT_TIMEOUT=${WLB_CURL_CONNECT_TIMEOUT:-10}
CURL_MAX_TIME=${WLB_CURL_MAX_TIME:-600}
require "$CURL" jq sha256sum

TAG=${1:-${CI_COMMIT_TAG:-}}
RELEASE_DIR=${2:-${WLB_RELEASE_DIR:-build/release}}

[[ -n $TAG ]] || die "podaj tag (albo ustaw CI_COMMIT_TAG)"
[[ $TAG =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "tag musi mieć format vX.Y.Z, jest '${TAG}'"
[[ -d $RELEASE_DIR ]] || die "brak katalogu wydania: $RELEASE_DIR"
[[ -s $RELEASE_DIR/SHA256SUMS ]] || die "brak SHA256SUMS w $RELEASE_DIR"
[[ -n ${CI_API_V4_URL:-} ]] || die "brak CI_API_V4_URL"
[[ -n ${CI_PROJECT_ID:-} ]] || die "brak CI_PROJECT_ID"
[[ -n ${GITLAB_RELEASE_TOKEN:-} ]] || die "brak GITLAB_RELEASE_TOKEN (scope api, protected+masked)"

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
    --header "PRIVATE-TOKEN: $GITLAB_RELEASE_TOKEN" "$url") ||
    die "curl GET $url"
  printf '%s' "$code"
}

http_write() { # http_write METODA URL [DANE] [PLIK_DO_UPLOADU] — kod HTTP
  local method=$1 url=$2 data=${3:-} upload=${4:-} code
  local args=(-sS -o "$TMP/response.out" -w '%{http_code}' -X "$method"
    --connect-timeout "$CURL_CONNECT_TIMEOUT" --max-time "$CURL_MAX_TIME"
    --header "PRIVATE-TOKEN: $GITLAB_RELEASE_TOKEN")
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
endstep

if [[ $DRY == 1 ]]; then
  echo "DRY-RUN: Release $TAG; pliki do publikacji:"
  printf '  %s\n' "${PUBLISH_FILES[@]}"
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
endstep

files_json=$(printf '%s\n' "${PUBLISH_FILES[@]}" | jq -R -s 'split("\n") | map(select(length > 0))')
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

  for f in "${PUBLISH_FILES[@]}"; do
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
