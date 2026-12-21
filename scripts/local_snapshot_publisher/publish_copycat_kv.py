#!/usr/bin/env python3
"""Mirror the core Copycat snapshots to a Workers Free KV namespace."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

INTERVALS = {
    "dashboard-feed.json": 360,
    "dashboard-tick.json": 360,
    "performance-index.json": 360,
    "api/status.json": 720,
}
MAX_DAILY_ATTEMPTS = 850
MAX_BYTES = 8 * 1024 * 1024
MAX_FILE_AGE = 540


def reserve(connection, key, digest, now, interval):
    day = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
    connection.execute("BEGIN IMMEDIATE")
    try:
        last = connection.execute(
            "SELECT attempted_at, digest FROM snapshots WHERE key=?", (key,)
        ).fetchone()
        if last and (now - last[0] < interval or last[1] == digest):
            return False
        attempts = connection.execute(
            "SELECT attempts FROM budget WHERE day=?", (day,)
        ).fetchone()
        if attempts and attempts[0] >= MAX_DAILY_ATTEMPTS:
            return False
        connection.execute(
            "INSERT INTO budget VALUES (?, 1) ON CONFLICT(day) "
            "DO UPDATE SET attempts=attempts+1", (day,)
        )
        connection.execute(
            "INSERT INTO snapshots VALUES (?, ?, NULL) ON CONFLICT(key) "
            "DO UPDATE SET attempted_at=excluded.attempted_at", (key, now)
        )
        connection.execute("DELETE FROM budget WHERE day < ?", (day,))
        return True
    finally:
        connection.commit()


def upload(root, db):
    account = os.environ["COPYCAT_KV_ACCOUNT_ID"]
    namespace = os.environ["COPYCAT_KV_NAMESPACE_ID"]
    token = os.environ["COPYCAT_KV_API_TOKEN"]
    base = (
        "https://api.cloudflare.com/client/v4/accounts/"
        f"{quote(account, safe='')}/storage/kv/namespaces/{quote(namespace, safe='')}/values/"
    )
    db.executescript("""
        CREATE TABLE IF NOT EXISTS snapshots (key TEXT PRIMARY KEY, attempted_at REAL, digest TEXT);
        CREATE TABLE IF NOT EXISTS budget (day TEXT PRIMARY KEY, attempts INTEGER NOT NULL);
    """)
    failed = False
    for key, interval in INTERVALS.items():
        path = root / key
        try:
            info = path.stat()
            now = time.time()
            if not (0 <= now - info.st_mtime < MAX_FILE_AGE and 0 < info.st_size <= MAX_BYTES):
                continue
            with path.open("rb") as stream:
                payload = stream.read(MAX_BYTES + 1)
            if len(payload) > MAX_BYTES or not isinstance(json.loads(payload), dict):
                continue
            digest = hashlib.sha256(payload).hexdigest()
            if not reserve(db, key, digest, now, interval):
                continue
            request = Request(
                base + quote(key, safe=""),
                data=payload,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/octet-stream"},
                method="PUT",
            )
            with urlopen(request, timeout=20) as response:
                if json.load(response).get("success") is not True:
                    raise ValueError("Cloudflare rejected the write")
            with db:
                db.execute("UPDATE snapshots SET digest=? WHERE key=?", (digest, key))
            print(f"Published {key}", flush=True)
        except FileNotFoundError:
            continue
        except HTTPError as error:
            print(f"KV write for {key} failed with HTTP {error.code}", file=sys.stderr)
            failed = True
            if error.code in (401, 403, 429):
                break
        except (URLError, OSError, ValueError) as error:
            print(f"Could not mirror {key}: {type(error).__name__}", file=sys.stderr)
            failed = True
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--ledger", type=Path, required=True)
    args = parser.parse_args()
    args.ledger.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(args.ledger, timeout=15)
    try:
        return upload(args.source, db)
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
