#!/bin/bash
# Installs the word server from this folder the way install.sh does, and uses it once.
set -euo pipefail
[ "$(id -u)" = 0 ] || exec sudo -E bash "$0" "$@"
here=$(cd "$(dirname "$0")/.." && pwd); folder=$(mktemp -d); public=http://127.0.0.1:5248; own=https://127.0.0.1:5249
trap 'sakamichi-words logs 20 & sleep 2; kill %1 2>/dev/null || true; sakamichi-words remove; rm -rf "$folder"' EXIT
mkdir "$folder/pack"; tar -cf "$folder/pack/source.tar" -C "$(dirname "$here")" --exclude=.git --exclude=dist --exclude=build "$(basename "$here")"; gzip "$folder/pack/source.tar"

SAKAMICHI_DIR="$folder/words" SAKAMICHI_SOURCE="file://$folder/pack/source.tar.gz" bash "$here/hosting/install.sh" words | tee "$folder/said"
password=$(sed -n 's/^密码：\([a-z0-9-]*\).*/\1/p' "$folder/said")
curl -fs --compressed $public/words.json | grep -q '"version":1,'
[ "$(curl -sk -o /dev/null -w '%{http_code}' $own/api/list)" = 401 ]
ask() { curl -sfk -b "$folder/visit" -c "$folder/visit" -H "Origin: $own" -H 'Content-Type: application/json' "$@"; }
ask -o /dev/null -d "{\"password\": \"$password\"}" $own/api/enter
ask -o /dev/null -d '{"do": "word", "ja": "試し", "zh": "试一下"}' $own/api/change
curl -fs --compressed $public/words.json | grep -q '试一下'
sakamichi-words stop >/dev/null; sakamichi-words start >/dev/null
curl -fs --compressed $public/words.json | grep -q '试一下'
sakamichi-words status | grep -q ':5248'
echo "the word server works"
