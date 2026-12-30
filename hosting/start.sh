#!/bin/sh
# Everything runs as a user without rights; only the folder for the data is made ready as root.
set -eu
if [ "$(id -u)" = 0 ]; then
    chown sakamichi:sakamichi /data
    chmod 700 /data
    find /data ! -user sakamichi -exec chown -h sakamichi:sakamichi {} +
    HOME=/home/sakamichi exec setpriv --reuid=sakamichi --regid=sakamichi --init-groups python /app/hosted.py "$@"
fi
exec python /app/hosted.py "$@"
