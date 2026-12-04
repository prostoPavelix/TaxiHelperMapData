"""Request at most three fresh-runner retries for a trusted transient Geofabrik failure."""
import json
import os
from pathlib import Path
import time
import urllib.request

from auto1_sources import NoRedirect

REPO = "prostoPavelix/TaxiHelperMapData"
WORKFLOW = ".github/workflows/geo4-auto1.yml"
MARKER = "Confirm transient GEO4 source failure"
SOURCE_JOBS = {"GEO4 plan", "GEO4 build"}


def trusted(run, main):
    return (
        type(run.get("id")) is int
        and type(run.get("run_attempt")) is int
        and 1 <= run["run_attempt"] < 4
        and run.get("conclusion") == "failure"
        and run.get("status") == "completed"
        and run.get("head_branch") == "main"
        and run.get("event") in {"schedule", "workflow_dispatch"}
        and run.get("path") == WORKFLOW
        and run.get("head_sha") == main
        and (run.get("head_repository") or {}).get("full_name") == REPO
    )


def flagged(jobs):
    return any(
        job.get("name") in SOURCE_JOBS and job.get("conclusion") == "failure"
        and any(step.get("name") == MARKER and step.get("conclusion") == "success"
                for step in job.get("steps", []))
        for job in jobs
    )


def api(path, method="GET"):
    request = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}/{path}", method=method,
        headers={"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"],
                 "Accept": "application/vnd.github+json", "User-Agent": "TaxiHelper-GEO4"},
    )
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=20) as response:
        raw = response.read(512*1024 + 1)
    if len(raw) > 512*1024:
        raise ValueError("RETRY_API_BOUND")
    return json.loads(raw) if raw else None


def main():
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())
    event_run = event["workflow_run"]
    main_sha = api("git/ref/heads/main")["object"]["sha"]
    if not trusted(event_run, main_sha):
        print("GEO4 automatic retry skipped for this run")
        return
    run_id, attempt = event_run["id"], event_run["run_attempt"]
    path = f"actions/runs/{run_id}"
    jobs = api(f"{path}/attempts/{attempt}/jobs?per_page=100")["jobs"]
    if not flagged(jobs):
        print("GEO4 failure did not exhaust a Geofabrik transport retry budget")
        return
    time.sleep(45)
    current = api(path)
    main_sha = api("git/ref/heads/main")["object"]["sha"]
    if current["run_attempt"] != attempt or not trusted(current, main_sha):
        print("GEO4 run or main changed while waiting")
        return
    api(f"{path}/rerun-failed-jobs", "POST")
    print(f"Scheduled new runner for GEO4 run {run_id}, attempt {attempt+1}")


if __name__ == "__main__":
    main()
