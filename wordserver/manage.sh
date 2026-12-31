#!/bin/bash
# sakamichi-words：管理这台服务器上的词库。hosting/install.sh 装好以后它就是 /usr/local/bin/sakamichi-words。
set -euo pipefail

HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
DIR=$(cd "$HERE/../.." && pwd)
NAME=sakamichi-words
PORT=5248
[ -f "$DIR/settings" ] && . "$DIR/settings"

fail() { echo "✗ $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || fail "需要管理员权限，前面加上 sudo"

usage() {
    cat <<TEXT
sakamichi-words status     现在怎么样，地址是什么
sakamichi-words password   换一个新的密码
sakamichi-words update     更新到最新版，改过的词都会留着
sakamichi-words logs       看运行记录
sakamichi-words stop       停下来；再运行用 sakamichi-words start
sakamichi-words remove     删掉程序，词库还留在 $DIR/data
TEXT
}

# 用 SSH 从哪个地址连进来的，服务器就在那里。
arrival() {
    local at=$$ found=""
    while [ "$at" -gt 1 ] && [ -z "$found" ]; do
        found=$(tr '\0' '\n' < "/proc/$at/environ" 2>/dev/null | sed -n 's/^SSH_CONNECTION=//p' | head -1)
        at=$(awk '/^PPid:/ {print $2}' "/proc/$at/status" 2>/dev/null || echo 0)
    done
    read -r _ _ ip _ <<< "$found" || true
    case ${ip:-} in ""|10.*|192.168.*|172.1[6-9].*|172.2[0-9].*|172.3[01].*|100.6[4-9].*|100.[7-9][0-9].*|100.1[01][0-9].*|100.12[0-7].*|127.*|*:*) ip="你的服务器IP" ;; esac
}

where() {
    local ip=""
    arrival
    echo "给大家用的地址：http://$ip:$PORT"
    echo "  填到软件的“设置 → 翻译 → 联网词库”里；用浏览器打开可以查词"
    echo "修改词库的网页：https://$ip:$((PORT + 1))"
    echo "  浏览器会提醒证书不受信任，因为证书是这台服务器自己做的。点“高级 → 继续访问”"
    echo
    echo "打不开的话，在服务器的防火墙和云服务商的安全组里放行 TCP $PORT 和 $((PORT + 1))。"
}

launch() {
    docker rm -f $NAME >/dev/null 2>&1 || true
    # The network of the server itself, so that wrong passwords are counted for whoever typed them.
    docker run -d --name $NAME --network host --init --restart unless-stopped --read-only --tmpfs /tmp \
        --cap-drop ALL --security-opt no-new-privileges --memory 256m --log-opt max-size=2m --log-opt max-file=2 \
        -e TZ="${TIME_ZONE:-Asia/Shanghai}" -e WORDS_PORT="$PORT" -v "$DIR/data:/data:Z" $NAME >/dev/null
    for _ in $(seq 40); do
        curl -fs -o /dev/null "http://127.0.0.1:$PORT/" && return
        sleep 0.5
    done
    docker logs --tail 15 $NAME >&2
    fail "没能启动。端口 $PORT 或 $((PORT + 1)) 被别的程序占用的话，在 $DIR/settings 里写 PORT=另一个数字，再运行 sakamichi-words start"
}

password() { docker exec $NAME python -m wordserver password; }

setup() {
    local first=1
    [ -f "$DIR/data/door.json" ] && first=0
    echo "② 准备运行环境（第一次要下载约 50 MB）"
    cp "$HERE/Dockerfile.dockerignore" "$HERE/../.dockerignore"
    docker build -q -f "$HERE/Dockerfile" -t $NAME "$HERE/.." >/dev/null || fail "没能准备好，看看上面的提示，再运行一次"
    if [ "$(basename "$(dirname "$HERE")")" = source.new ]; then
        rm -rf "$DIR/source.old"
        [ -d "$DIR/source" ] && mv "$DIR/source" "$DIR/source.old"
        mv "$DIR/source.new" "$DIR/source"
        rm -rf "$DIR/source.old"
    fi
    chmod +x "$DIR/source/wordserver/manage.sh"
    ln -sf "$DIR/source/wordserver/manage.sh" /usr/local/bin/sakamichi-words
    mkdir -p "$DIR/data"
    chown 4647:4647 "$DIR/data"
    chmod 700 "$DIR/data"
    echo "③ 启动"
    launch
    docker image prune -f >/dev/null 2>&1 || true
    echo
    echo "✓ 装好了，会一直在后台运行，服务器重启以后也会自己启动。"
    echo
    [ $first = 1 ] && echo "密码：$(password)    （忘了就运行 sakamichi-words password 换一个）"
    where
}

case ${1:-} in
    setup) setup ;;
    status)
        docker ps -a --filter "name=^$NAME\$" --format '{{.Status}}' | sed 's/^/状态：/'
        docker logs --tail 1 $NAME 2>/dev/null || true
        where ;;
    password) echo "新密码：$(password)" ;;
    start) launch; where ;;
    stop) docker stop $NAME >/dev/null; echo "停下来了" ;;
    logs) docker logs --tail "${2:-100}" -f $NAME ;;
    update) curl -fsSL "https://raw.githubusercontent.com/ruby4heart/n46mesg/${SAKAMICHI_BRANCH:-claude/standalone-desktop-app}/hosting/install.sh" | SAKAMICHI_DIR="$DIR" bash -s words ;;
    remove)
        docker rm -f $NAME >/dev/null 2>&1 || true
        docker image rm -f $NAME >/dev/null 2>&1 || true
        rm -rf "$DIR/source" "$DIR/settings" /usr/local/bin/sakamichi-words
        echo "删掉了。词库还在 $DIR/data，不要了再自己删" ;;
    *) usage ;;
esac
