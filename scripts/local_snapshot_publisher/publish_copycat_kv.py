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

FILES = {
    "dashboard-feed.json": "snapshot_generated_at_ms",
    "dashboard-tick.json": "snapshot_generated_at_ms",
    "performance-index.json": "latest_ts_ms",
    "api/status.json": "updated_at_ms",
}
PACK = "core-v1.pack"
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


def pack_files(root, now):
    directory, parts = {}, []
    offset = 0
    for key, field in FILES.items():
        try:
            path = root / key
            if path.is_symlink() or not 0 <= now - path.stat().st_mtime < MAX_FILE_AGE:
                raise ValueError("Invalid file age or path")
            with path.open("rb") as stream:
                data = stream.read(MAX_BYTES + 1)
            if not 0 < len(data) <= MAX_BYTES:
                raise ValueError("Invalid file size")
            obj = json.loads(data)
            if not isinstance(obj, dict) or not 0 <= now - float(obj[field]) / 1000 < MAX_FILE_AGE:
                raise ValueError("Invalid timestamp")
        except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
            print(f"Skipped {key}: {type(exc).__name__}", file=sys.stderr)
            continue
        directory[key] = [offset, len(data)]
        parts.append(data)
        offset += len(data)
    if not directory or offset > 20 * 1024 * 1024:
        raise ValueError("Missing or oversized public data")
    return json.dumps(directory, separators=(",", ":")).encode() + b"\n" + b"".join(parts), directory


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
    try:
        now = time.time()
        payload, directory = pack_files(root, now)
        digest = hashlib.sha256(payload).hexdigest()
        if not reserve(db, PACK, digest, now, 120):
            print("No write: unchanged, throttled or daily limit reached")
            return 0
        request = Request(
            base + PACK + "?expiration_ttl=600",
            data=payload,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/octet-stream"},
            method="PUT",
        )
        with urlopen(request, timeout=20) as response:
            if json.load(response).get("success") is not True:
                raise ValueError("Cloudflare rejected the write")
        with db:
            db.execute("UPDATE snapshots SET digest=? WHERE key=?", (digest, PACK))
        print("Published core-v1.pack:", ", ".join(directory), flush=True)
        return 0
    except HTTPError as error:
        print(f"KV write failed with HTTP {error.code}", file=sys.stderr)
    except (URLError, OSError, ValueError) as error:
        print(f"Could not mirror snapshots: {type(error).__name__}", file=sys.stderr)
    return 1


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
