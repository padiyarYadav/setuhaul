#!/bin/sh
# Fix ownership of the (possibly root-owned) data volume, then drop privileges and exec the command.
set -eu
if [ "$(id -u)" = "0" ]; then
  chown app:app /data
  exec setpriv --reuid=10001 --regid=10001 --init-groups "$@"
fi
exec "$@"
