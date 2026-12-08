import json
import os
import subprocess
import sys
from uuid import uuid4

import pytest


SECRET = "demo-secret-keep-out-of-bundle-4d8d"
BASELINE = {"id": "pre-upgrade", "title": "Original dispatch job"}
RECOVERY = {"id": "recovery-check", "title": "Recovery dispatch job"}


@pytest.mark.compose
def test_volume_ownership_incident_and_recovery(tmp_path):
    project = "diagnostics-test-" + uuid4().hex[:10]
    wsl = os.environ.get("LAB_DOCKER") == "wsl"
    docker = ["wsl.exe", "env", "LAB_PORT=0"] if wsl else []
    compose = [*docker, "docker", "compose", "--project-name", project, "-f", "compose.yml"]
    env = {**os.environ, "LAB_PORT": "0"}

    def docker_run(*arguments, upgrade=False):
        files = ["-f", "compose.upgrade.yml"] if upgrade else []
        result = subprocess.run([*compose, *files, *arguments], env=env, capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=360)
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout

    def cli(*arguments, expected_exit=0, confirmation=None):
        address = docker_run("port", "app", "8080").strip()
        transport = ["--wsl"] if wsl else []
        result = subprocess.run(
            [sys.executable, "diagnostics.py", *transport, "--project-name", project,
             "--base-url", "http://" + address, *arguments],
            input=confirmation, capture_output=True, text=True, encoding="utf-8", timeout=55,
        )
        assert result.returncode == expected_exit, result.stdout + result.stderr
        return result.stdout

    def check_job(command, job, status, expected_exit=0):
        arguments = [command, job["id"]]
        if command == "save":
            arguments.append(job["title"])
        result = json.loads(cli(*arguments, expected_exit=expected_exit))
        assert result["http_status"] == status
        if status in (200, 201):
            assert result["body"] == job
        return result["body"]

    try:
        docker_run("up", "-d", "--build", "--wait", "--wait-timeout", "60")
        assert json.loads(cli("health"))["body"] == {"status": "ok", "release": "baseline"}
        check_job("save", BASELINE, 201)
        check_job("read", BASELINE, 200)

        docker_run("up", "-d", "--wait", "--wait-timeout", "60", "app", upgrade=True)
        health = json.loads(cli("health"))
        assert health == {"http_status": 200, "body": {"status": "ok", "release": "upgrade"}}
        failed = check_job("save", RECOVERY, 503, expected_exit=1)
        assert failed["error"] == "permission_denied"
        assert SECRET in docker_run("logs", "--no-color", "--no-log-prefix", "app")

        evidence_file = tmp_path / "incident.bundle.json"
        preview = cli("collect", failed["requestId"], "--output", str(evidence_file), confirmation="y\n")
        assert preview == evidence_file.read_text(encoding="utf-8")
        assert SECRET not in preview
        evidence = json.loads(preview)
        assert evidence["service"] == {"state": "running", "health": "healthy", "health_http": 200}
        assert evidence["runtime"] == {"uid": 10002, "gid": 10002}
        assert evidence["directory"] == {"owner_uid": 10001, "owner_gid": 10001, "mode": "0700"}
        assert evidence["save_error"]["request_id"] == failed["requestId"]

        diagnosis = json.loads(cli("diagnose", str(evidence_file)))
        assert diagnosis["finding"] == "ownership_mismatch"
        del evidence["directory"]
        partial = tmp_path / "incomplete.bundle.json"
        partial.write_text(json.dumps(evidence), encoding="utf-8")
        assert json.loads(cli("diagnose", str(partial), expected_exit=2))["finding"] == "insufficient_evidence"

        docker_run("stop", "app", upgrade=True)
        docker_run("run", "--rm", "--no-deps", "repair", upgrade=True)
        docker_run("up", "-d", "--wait", "--wait-timeout", "60", "app", upgrade=True)
        check_job("save", RECOVERY, 201)
        docker_run("up", "-d", "--force-recreate", "--wait", "--wait-timeout", "60", "app", upgrade=True)
        check_job("read", BASELINE, 200)
        check_job("read", RECOVERY, 200)
    finally:
        docker_run("down", "--volumes", "--remove-orphans", upgrade=True)
