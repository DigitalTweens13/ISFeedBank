"""Public GitHub, no webhook listener, tokens or SSH keys on the runner."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.request

REPO = "DigitalTweens13/ISFeedBank"
ORIGIN = f"https://github.com/{REPO}.git"
WORKFLOW = ".github/workflows/mvp.yml"
STATE = Path("/var/lib/isfeedbank-auto")
DEPLOY = Path("/usr/local/lib/isfeedbank/release.sh")


def main_head():
    output = subprocess.check_output(
        ["git", "ls-remote", "--exit-code", ORIGIN, "refs/heads/main"],
        text=True, timeout=40,
    )
    sha, ref = output.split()
    if ref != "refs/heads/main" or not re.fullmatch("[a-f0-9]{40}", sha):
        raise ValueError("Unexpected Git reference")
    return sha


def approved(sha, runs):
    # A successful PR job, a manual test and an earlier successful rerun do not qualify.
    if not runs:
        return False
    run = max(runs, key=lambda item: int(item["id"]))
    return (
        run.get("event") == "push" and run.get("head_branch") == "main"
        and run.get("head_sha") == sha and run.get("path") == WORKFLOW
        and (run.get("head_repository") or {}).get("full_name") == REPO
        and run.get("status") == "completed" and run.get("conclusion") == "success"
    )


def checks_passed(sha):
    url = (f"https://api.github.com/repos/{REPO}/actions/workflows/mvp.yml/runs"
           f"?branch=main&event=push&head_sha={sha}&per_page=10")
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                             "User-Agent": "ISFeedBank-deploy"})
    with urllib.request.urlopen(req, timeout=25) as response:
        return approved(sha, json.load(response)["workflow_runs"])


def run(expected=None):
    sha = main_head()
    if expected is not None:
        if sha != expected or not checks_passed(sha):
            raise SystemExit("Deployment stopped: main or workflow status changed")
        return
    current = (STATE / "current").read_text().strip()
    if sha == current:
        print("Already deployed", sha)
        return
    if not checks_passed(sha):
        print("No successful main check for", sha)
        return
    subprocess.run(["bash", str(DEPLOY), ORIGIN, sha], check=True)


if __name__ == "__main__":
    os.umask(0o077)
    if len(sys.argv) == 1:
        run()
    elif len(sys.argv) == 3 and sys.argv[1] == "--check":
        run(sys.argv[2])
    else:
        raise SystemExit("Usage: watch.py [--check SHA]")
