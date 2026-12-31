#!/bin/bash
# 把 sakamichimsg 装到自己的服务器上，24 小时接收：
#   curl -fsSL https://raw.githubusercontent.com/ruby4heart/n46mesg/claude/standalone-desktop-app/hosting/install.sh | sudo bash
# 只用到 /opt/sakamichimsg、一个 Docker 容器和 /usr/local/bin/sakamichi。说明见同一个文件夹里的 README.md。
# 最后写成 bash -s words，装的是词库服务器，见 wordserver/README.md。
set -euo pipefail

if [ "${1:-}" = words ]; then
    PART=wordserver ROOM=1000000 DIR=${SAKAMICHI_DIR:-/opt/sakamichi-words}
else
    PART=hosting ROOM=3000000 DIR=${SAKAMICHI_DIR:-/opt/sakamichimsg}
fi
BRANCH=${SAKAMICHI_BRANCH:-claude/standalone-desktop-app}
SOURCE=${SAKAMICHI_SOURCE:-https://codeload.github.com/ruby4heart/n46mesg/tar.gz/refs/heads/$BRANCH}

fail() { echo "✗ $*" >&2; exit 1; }

main() {
    [ "$(uname -s)" = Linux ] || fail "只能装在 Linux 服务器上"
    [ "$(id -u)" = 0 ] || fail "需要管理员权限：在命令里的 bash 前面加上 sudo"
    case $(uname -m) in x86_64|aarch64) ;; *) fail "只支持 64 位的 x86 和 ARM 服务器，这台是 $(uname -m)" ;; esac
    for tool in curl tar; do command -v $tool >/dev/null || fail "缺少 $tool，请先装上它"; done

    if ! command -v docker >/dev/null; then
        answer=""
        if { : < /dev/tty; } 2>/dev/null; then
            read -rp "这台服务器还没有 Docker。现在用 Docker 官方的脚本装上吗？[Y/n] " answer < /dev/tty
        else
            answer=n
        fi
        [[ $answer =~ ^[Nn] ]] && fail "请先装好 Docker（https://docs.docker.com/engine/install/），再运行一次"
        script=$(mktemp)
        curl -fsSL https://get.docker.com -o "$script" && sh "$script" || fail "Docker 没有装上"
        rm -f "$script"
    fi
    docker info >/dev/null 2>&1 || fail "Docker 没有在运行，先启动它：systemctl start docker"

    room=$(df -Pk "$(docker info -f '{{.DockerRootDir}}')" 2>/dev/null | awk 'NR==2 {print $4}')
    [ "${room:-9999999}" -ge $ROOM ] || fail "硬盘空间不够：至少要空出 $((ROOM / 1000000)) GB"

    echo "① 下载程序"
    mkdir -p "$DIR"
    rm -rf "$DIR/source.new"
    mkdir "$DIR/source.new"
    curl -fsSL --retry 3 "$SOURCE" | tar -xz --strip-components=1 -C "$DIR/source.new" || fail "没能从 GitHub 下载，过一会儿再试"
    [ -f "$DIR/source.new/$PART/manage.sh" ] || fail "下载的内容不完整，过一会儿再试"
    exec bash "$DIR/source.new/$PART/manage.sh" setup
}

main
