#!/usr/bin/env bash
# Install the Ubuntu CJK fonts for browser tests without an unbounded apt download.
set -euo pipefail

has_korean_font() {
  [[ "$(fc-match -f '%{family}' 'Noto Sans CJK KR')" == *"Noto Sans CJK KR"* ]]
}

if has_korean_font; then
  exit 0
fi

# Resolve both the path and SHA-256 through Ubuntu's signed package index.
sudo timeout -k 5s 100s apt-get -o Acquire::Retries=2 -o Acquire::http::Timeout=15 \
  -o Acquire::https::Timeout=15 update -qq
record="$(apt-cache show --no-all-versions fonts-noto-cjk)"
path="$(awk '/^Filename: / {print $2; exit}' <<< "$record")"
digest="$(awk '/^SHA256: / {print $2; exit}' <<< "$record")"
[[ "$path" =~ ^pool/main/f/fonts-noto-cjk/fonts-noto-cjk_[A-Za-z0-9.+~_-]+_all\.deb$ ]]
[[ "$digest" =~ ^[a-f0-9]{64}$ ]]

work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
for mirror in archive.ubuntu.com azure.archive.ubuntu.com; do
  if curl --fail --silent --show-error --connect-timeout 10 --max-time 60 \
      -o "$work/fonts.deb" "https://$mirror/ubuntu/$path"; then
    echo "$digest  $work/fonts.deb" | sha256sum --check --strict -
    dpkg-deb --extract "$work/fonts.deb" "$work/package"
    dest="${XDG_DATA_HOME:-$HOME/.local/share}/fonts/holodori-ci"
    mkdir -p "$dest"
    cp -R "$work/package/usr/share/fonts/." "$dest/"
    fc-cache -f "$dest"
    if has_korean_font; then
      echo "Verified fonts-noto-cjk from $mirror"
      exit 0
    fi
    echo "::error::Noto Sans CJK KR is unavailable after installing the verified fonts"
    exit 1
  fi
  echo "::warning::Could not download fonts-noto-cjk from $mirror"
done
echo "::error::All Ubuntu CJK font downloads failed"
exit 1
