"""Turn Upwork job IDs into short one-way hashes, so repeat snapshots can track jobs without storing IDs.

Usage:
    python jobhash.py ID [ID ...]        # prints one 10-character hash per ID
    echo ID | python jobhash.py          # or read IDs from stdin, one per line

Snapshots store [hash, created_date] pairs under "tracked" / "seen" (see snapshot-schema.md). The hash
is not a secret (job IDs are guessable), it only keeps raw IDs and URLs out of the files you keep and share.
"""
import hashlib
import sys


def short_hash(job_id):
    return hashlib.sha256(str(job_id).strip().encode()).hexdigest()[:10]


if __name__ == "__main__":
    ids = sys.argv[1:] or [ln for ln in sys.stdin.read().split() if ln]
    for i in ids:
        print(short_hash(i))
