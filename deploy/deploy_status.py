"""Write data/deploy-status.json for Settings → Updates in the dashboard (run by update.sh).

Usage (from the live checkout): python3 -I deploy/deploy_status.py STAGING_COMMIT "last message"
Standard library only. The bot itself has no git, so this is how it learns which versions exist.
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()


def commit(sha):
    h, subject, when = git("log", "-1", "--format=%H%x00%s%x00%cI", sha).split("\0")
    return {"sha": h, "subject": subject, "date": when}


def domain(env_file=".env"):
    try:
        with open(env_file) as f:
            for line in f:
                if line.startswith("DOMAIN="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def build(staging, message, history_file="data/deploy-history.txt"):
    live = git("rev-parse", "HEAD")
    waiting = []
    out = git("log", "--format=%H%x00%s%x00%cI", f"{live}..{staging}")
    for line in out.splitlines()[:30]:
        h, subject, when = line.split("\0")
        waiting.append({"sha": h, "subject": subject, "date": when})
    previous = None
    try:
        with open(history_file) as f:
            lines = [x.strip() for x in f if x.strip()]
        if lines:
            previous = commit(lines[-1])
    except (OSError, subprocess.CalledProcessError):
        pass
    d = domain()
    return {
        "live": commit(live),
        "preview": commit(staging),
        "waiting": waiting,               # newest first; Approve takes the newest
        "previous": previous,             # what Undo goes back to
        "preview_url": f"https://preview.{d}" if d else "",
        "message": message,
        "checked": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def main():
    staging, message = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "")
    try:                                  # keep the last action's message until there's a new one
        with open("data/deploy-status.json") as f:
            old = json.load(f)
        if not message:
            message = old.get("message", "")
    except (OSError, ValueError):
        pass
    status = build(staging, message)
    tmp = "data/deploy-status.json.tmp"
    with open(tmp, "w") as f:
        json.dump(status, f, indent=1)
    os.chmod(tmp, 0o644)
    os.replace(tmp, "data/deploy-status.json")


if __name__ == "__main__":
    main()
