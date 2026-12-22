#!/bin/bash
# Run as the Oracle opc account after the Pages reader is deployed.
set -euo pipefail
umask 077
cd "$HOME/copycat/kv-publisher"
unit=copycat-kv-publisher
file=publish_copycat_kv.py
old=da3700ad105beb9300124a43b2f00da1510539fcb260b302bcc1aa42983bcd32
new=4894151f1133916dcaf8de6f97d5c152a01dea3c25d286276f3be97c7035c17c
systemctl is-active --quiet "$unit.timer"
test -s writes.sqlite
test "$(systemctl show "$unit.timer" -p Unit --value)" = "$unit.service"
if echo "$new  $file" | sha256sum -c --status; then
  echo "Already installed"
  exit 0
fi
echo "$old  $file" | sha256sum -c -
curl -fsS --max-time 20 -D - -o /dev/null https://copycat-dd8.pages.dev/copycat-snapshots/dashboard-feed.json | grep -i '^x-copycat-source:'
tmp=$(mktemp ./publisher.XXXXXXXX)
trap 'rm -f "$tmp"' EXIT
curl -fsSL --max-time 30 https://raw.githubusercontent.com/pm-yrk/Copycat-hl/7b7508921d58f413b2139204c042cf6c89a70498/scripts/local_snapshot_publisher/publish_copycat_kv.py -o "$tmp"
echo "$new  $tmp" | sha256sum -c -
/usr/bin/python3 - "$tmp" <<'PY'
from pathlib import Path
import runpy,sys,time
mod=runpy.run_path(sys.argv[1])
_,files=mod['pack_files'](Path('../handover-live-v1/out'),time.time())
if len(files)!=4:
    raise SystemExit('Expected four fresh source files. No change made.')
PY
backup=$(mktemp ./before-pack.XXXXXXXX)
cp -p "$file" "$backup"
echo "Backup $backup"
cleanup() {
  rc=$?
  trap - EXIT
  if [ "$rc" != 0 ]; then
    cp -p "$backup" "$file"
    echo "Restored previous publisher"
  fi
  rm -f "$tmp"
  sudo -n systemctl start "$unit.timer"
  exit "$rc"
}
sudo -n systemctl stop "$unit.timer"
trap cleanup EXIT
test "$(systemctl show "$unit.service" -p ActiveState --value)" = inactive
echo "$old  $file" | sha256sum -c -
mv "$tmp" "$file"
sudo -n systemctl start "$unit.service"
sudo -n journalctl -u "$unit.service" -n 6 --no-pager -o cat
/usr/bin/python3 - <<'PY'
import sqlite3,time
db=sqlite3.connect('file:writes.sqlite?mode=ro',uri=True)
print('Daily attempts',db.execute('select * from budget').fetchall())
row=db.execute("select attempted_at,digest from snapshots where key='core-v1.pack'").fetchone()
if not row or not row[1] or time.time()-row[0]>120:
    raise SystemExit('No confirmed pack write')
PY
