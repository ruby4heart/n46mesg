#!/bin/bash
# Starts the image once and looks whether the page and the window for signing in work.
set -euo pipefail
folder=$(mktemp -d); page=http://127.0.0.1:5246
sudo=$([ "$(id -u)" = 0 ] || echo sudo)
$sudo mkdir -p "$folder/data"; $sudo chown 4646:4646 "$folder/data"
docker run --detach --name sakamichimsg-try --network host --shm-size 512m --volume "$folder/data:/data" sakamichimsg >/dev/null
trap 'docker logs --tail 30 sakamichimsg-try; docker rm --force sakamichimsg-try >/dev/null; $sudo rm -rf "$folder"' EXIT

for _ in $(seq 100); do curl -s -o /dev/null $page && break; sleep 0.3; done
password=$(docker exec --user sakamichi sakamichimsg-try python /app/hosted.py password | tail -1)
[ "$(curl -s -o /dev/null -w '%{http_code}' $page/api/status)" = 401 ]
ask() { curl -sf -b "$folder/visit" -c "$folder/visit" -H 'Content-Type: application/json' "$@"; }
ask -d "{\"password\": \"$password\"}" $page/api/door/enter >/dev/null
ask $page/ | grep -q '<html data-hosted'
ask -d '{"service_id": "nogizaka", "screen": {"width": 900, "height": 600}}' $page/api/token-maintenance/login >/dev/null
for _ in $(seq 60); do
    ask -o "$folder/picture.jpg" $page/api/screen/picture || true
    [ -s "$folder/picture.jpg" ] && break
    sleep 0.5
done
head -c 3 "$folder/picture.jpg" | od -An -tx1 | grep -q 'ff d8 ff'
ask -d '{"leave": true}' $page/api/screen >/dev/null
echo "the page and the window work"
