#!/bin/bash
# sakamichi：管理这台服务器上的 sakamichimsg。install.sh 装好以后它就是 /usr/local/bin/sakamichi。
set -euo pipefail

HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
DIR=$(cd "$HERE/../.." && pwd)
NAME=sakamichimsg
PORT=5246
OPEN=0
[ -f "$DIR/settings" ] && . "$DIR/settings"

fail() { echo "✗ $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || fail "需要管理员权限，前面加上 sudo"

usage() {
    cat <<TEXT
sakamichi status     现在怎么样，网页在哪里
sakamichi password   换一个新的网页密码
sakamichi open       允许从外面直接打开网页（加密，要密码）
sakamichi close      只允许从服务器自己这里打开（默认）
sakamichi update     更新到最新版，消息、设置和登录都会留着
sakamichi logs       看运行记录
sakamichi stop       停下来；再运行用 sakamichi start
sakamichi remove     删掉程序，消息和设置还留在 $DIR/data
TEXT
}

keep() { printf 'PORT=%s\nOPEN=%s\n' "$PORT" "$OPEN" > "$DIR/settings"; }

# 从哪个地址、哪个端口用 SSH 连进来的，网页也就在那里。
arrival() {
    local at=$$ found=""
    while [ "$at" -gt 1 ] && [ -z "$found" ]; do
        found=$(tr '\0' '\n' < "/proc/$at/environ" 2>/dev/null | sed -n 's/^SSH_CONNECTION=//p' | head -1)
        at=$(awk '/^PPid:/ {print $2}' "/proc/$at/status" 2>/dev/null || echo 0)
    done
    read -r _ _ IP SSH_PORT <<< "$found" || true
    case ${IP:-} in ""|10.*|192.168.*|172.1[6-9].*|172.2[0-9].*|172.3[01].*|100.6[4-9].*|100.[7-9][0-9].*|100.1[01][0-9].*|100.12[0-7].*|127.*|*:*) IP="你的服务器IP" ;; esac
    PORT_OPTION=""
    [ -z "${SSH_PORT:-}" ] || [ "$SSH_PORT" = 22 ] || PORT_OPTION=" -p $SSH_PORT"
}

where() {
    arrival
    if [ "$OPEN" = 1 ]; then
        echo "网页：https://$IP:$((PORT + 1))"
        echo "  · 打不开的话，在服务器的防火墙和云服务商的安全组里放行 TCP $((PORT + 1))"
        echo "  · 浏览器会提醒证书不受信任，因为证书是这台服务器自己做的。点“高级 → 继续访问”"
    else
        echo "网页：先在自己的电脑上打开终端（Windows 用 PowerShell），运行下面这句，窗口不要关："
        echo
        echo "    ssh -L $PORT:127.0.0.1:$PORT$PORT_OPTION ${SUDO_USER:-root}@$IP"
        echo
        echo "  然后在电脑的浏览器里打开 http://localhost:$PORT"
        echo "  不想每次都连 SSH，或者想用手机看：sakamichi open"
    fi
}

launch() {
    docker stop -t 40 $NAME >/dev/null 2>&1 || true
    docker rm -f $NAME >/dev/null 2>&1 || true
    # The network of the server itself: that is how an AstrBot on it is found, in Docker or not.
    docker run -d --name $NAME --network host --init --restart unless-stopped --stop-timeout 40 --shm-size 256m \
        --log-opt max-size=5m --log-opt max-file=3 \
        -e TZ="${TIME_ZONE:-Asia/Shanghai}" -e SAKAMICHIMSG_PORT="$PORT" -e SAKAMICHIMSG_OPEN="$OPEN" \
        -v "$DIR/data:/data:Z" $NAME >/dev/null
    for _ in $(seq 60); do
        curl -fs -o /dev/null "http://127.0.0.1:$PORT/" && return
        sleep 0.5
    done
    docker logs --tail 15 $NAME >&2
    fail "没能启动。端口 $PORT 被别的程序占用的话，在 $DIR/settings 里换一个，再运行 sakamichi start"
}

password() { docker exec -u sakamichi $NAME python /app/hosted.py password; }

setup() {
    local first=1
    [ -f "$DIR/data/state/door.json" ] && first=0
    echo "② 准备运行环境（第一次要下载浏览器和字体，约 500 MB，需要几分钟）"
    cp "$HERE/Dockerfile.dockerignore" "$HERE/../.dockerignore"
    docker build -q -f "$HERE/Dockerfile" -t $NAME "$HERE/.." >/dev/null || fail "没能准备好，看看上面的提示，再运行一次"
    if [ $first = 1 ] && { : < /dev/tty; } 2>/dev/null; then
        echo
        echo "网页怎么打开？"
        echo "  1  只从这台服务器自己打开，电脑用 SSH 连过来看。不用放行端口（默认）"
        echo "  2  直接用 https://服务器IP:$((PORT + 1)) 打开，手机也能看。要放行这个端口"
        local answer=""
        read -rp "选 1 或 2：" answer < /dev/tty
        [ "$answer" = 2 ] && OPEN=1
    fi
    if [ "$(basename "$(dirname "$HERE")")" = source.new ]; then
        rm -rf "$DIR/source.old"
        [ -d "$DIR/source" ] && mv "$DIR/source" "$DIR/source.old"
        mv "$DIR/source.new" "$DIR/source"
        rm -rf "$DIR/source.old"
    fi
    keep
    ln -sf "$DIR/source/hosting/manage.sh" /usr/local/bin/sakamichi
    chmod +x "$DIR/source/hosting/manage.sh"
    mkdir -p "$DIR/data"
    echo "③ 启动"
    launch
    docker image prune -f >/dev/null 2>&1 || true
    echo
    echo "✓ 装好了，会一直在后台运行，服务器重启以后也会自己启动。"
    echo
    [ $first = 1 ] && echo "密码：$(password)    （忘了就运行 sakamichi password 换一个）"
    where
    echo
    [ $first = 1 ] && echo "进去以后：设置 → 账号，登录 Message；设置 → 转发，连接 Telegram 或 QQ（AstrBot）。"
    return 0
}

case ${1:-} in
    setup) setup ;;
    status)
        docker ps -a --filter "name=^$NAME\$" --format '{{.Status}}' | sed 's/^/状态：/'
        docker stats --no-stream --format '内存：{{.MemUsage}}' $NAME 2>/dev/null || true
        echo "数据：$(du -sh "$DIR/data" | cut -f1)，在 $DIR/data"
        where ;;
    password) echo "新密码：$(password)" ;;
    open) OPEN=1; keep; launch; where ;;
    close) OPEN=0; keep; launch; where ;;
    start) launch; where ;;
    stop) docker stop -t 40 $NAME >/dev/null; echo "停下来了" ;;
    logs) docker logs --tail "${2:-100}" -f $NAME ;;
    update) curl -fsSL "https://raw.githubusercontent.com/ruby4heart/n46mesg/${SAKAMICHI_BRANCH:-claude/standalone-desktop-app}/hosting/install.sh" | SAKAMICHI_DIR="$DIR" bash ;;
    remove)
        docker stop -t 40 $NAME >/dev/null 2>&1 || true
        docker rm -f $NAME >/dev/null 2>&1 || true
        docker image rm -f $NAME >/dev/null 2>&1 || true
        rm -rf "$DIR/source" "$DIR/settings" /usr/local/bin/sakamichi
        echo "删掉了。消息和设置还在 $DIR/data，不要了再自己删" ;;
    *) usage ;;
esac
