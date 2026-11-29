#!/usr/bin/env bash
# The CatBoost R package is not on CRAN; it is installed from the official GitHub release asset.
# The asset name can change between versions, so it is DISCOVERED through the GitHub API (not hard-coded).
# If it cannot be installed (no network, or no asset for this architecture) the image is still built; only CatBoost in R
# is unavailable and `python -m tsfstudio doctor` says so. To make it mandatory: --build-arg CATBOOST_REQUIRED=1
set -u
VER="${CATBOOST_VERSION:?CATBOOST_VERSION gerekli}"
REQ="${CATBOOST_REQUIRED:-0}"
ARCH="$(uname -m)"

fail() {
  echo "WARNING: the CatBoost R package could not be installed: $1" >&2
  if [ "$REQ" = "1" ]; then exit 1; fi
  exit 0
}

# v1.2.10 assets (checked): catboost-R-Linux-<v>.tgz, catboost-R-linux-x86_64-<v>.tgz, catboost-R-linux-aarch64-<v>.tgz
case "$ARCH" in
  x86_64|amd64)  PAT='catboost-R-linux-x86_64-'  ; FALLBACK='catboost-R-Linux-' ;;
  aarch64|arm64) PAT='catboost-R-linux-aarch64-' ; FALLBACK='' ;;
  *) fail "desteklenmeyen mimari ($ARCH)" ;;
esac

API="https://api.github.com/repos/catboost/catboost/releases/tags/v${VER}"
JSON="$(curl -fsSL --retry 3 --retry-delay 2 "$API")" || fail "could not reach the GitHub API ($API)"
URLS="$(printf '%s' "$JSON" | grep -o '"browser_download_url": *"[^"]*"' | sed 's/.*"\(http[^"]*\)"/\1/')"
URL="$(printf '%s\n' "$URLS" | grep -i "$PAT" | head -n 1)"
if [ -z "$URL" ] && [ -n "$FALLBACK" ]; then
  URL="$(printf '%s\n' "$URLS" | grep -i "$FALLBACK" | grep -vi 'aarch64\|arm' | head -n 1)"
fi
[ -n "$URL" ] || fail "no R package asset for $ARCH in release v${VER}"
echo "CatBoost R asset: $URL"

TMP="$(mktemp -d)"
curl -fsSL --retry 3 --retry-delay 2 -o "$TMP/catboost.tgz" "$URL" || fail "indirilemedi"
R CMD INSTALL --no-multiarch --no-test-load --no-staged-install "$TMP/catboost.tgz" || fail "R CMD INSTALL failed"
Rscript -e 'suppressPackageStartupMessages(library(catboost)); cat("catboost", as.character(packageVersion("catboost")), "loaded\n")' \
  || fail "the package could not be loaded"
rm -rf "$TMP"
