import io
import json
import os
import subprocess
import sys

import pytest

import diagnostics


REQUEST_ID = "7" * 32
SECRET = "demo-secret-keep-out-of-bundle-4d8d"


def simulate_observations(monkeypatch):
    unrelated = {"event": "job_save_failed", "requestId": "8" * 32, "operation": "save_job", "code": "permission_denied"}
    matching = {**unrelated, "requestId": REQUEST_ID, "diagnosticNoise": SECRET}
    outputs = {
        "ps": json.dumps({"Service": "app", "State": "running", "Health": "healthy", "Labels": SECRET}),
        "exec": "10002\n10002\n10001 10001 700\n",
        "logs": "\n".join([SECRET, json.dumps(unrelated), json.dumps(matching)]),
    }
    monkeypatch.setattr(diagnostics, "docker_output", lambda _, *arguments: outputs[arguments[0]])
    monkeypatch.setattr(diagnostics, "request_json", lambda *_: (200, {"status": "ok"}))


def test_collects_only_allowed_fields_and_matches_the_failed_request(monkeypatch):
    simulate_observations(monkeypatch)
    bundle = diagnostics.collect(["docker", "compose"], "http://127.0.0.1:18054", REQUEST_ID)
    assert bundle == {
        "version": 1,
        "service": {"state": "running", "health": "healthy", "health_http": 200},
        "runtime": {"uid": 10002, "gid": 10002},
        "directory": {"owner_uid": 10001, "owner_gid": 10001, "mode": "0700"},
        "save_error": {"request_id": REQUEST_ID, "operation": "save_job", "code": "permission_denied"},
    }
    assert SECRET not in diagnostics.render(bundle)
    assert diagnostics.diagnose(bundle)["finding"] == "ownership_mismatch"


@pytest.mark.parametrize("missing", ["directory", "save_error"])
def test_insufficient_evidence_when_a_required_observation_is_missing(monkeypatch, missing):
    simulate_observations(monkeypatch)
    bundle = diagnostics.collect(["docker", "compose"], "http://127.0.0.1:18054", REQUEST_ID)
    del bundle[missing]
    assert diagnostics.diagnose(bundle)["finding"] == "insufficient_evidence"


def test_different_request_and_more_permissive_mode_do_not_confirm_the_cause(monkeypatch):
    simulate_observations(monkeypatch)
    bundle = diagnostics.collect(["docker", "compose"], "http://127.0.0.1:18054", "9" * 32)
    assert bundle["save_error"] is None
    assert diagnostics.diagnose(bundle)["finding"] == "insufficient_evidence"
    bundle = diagnostics.collect(["docker", "compose"], "http://127.0.0.1:18054", REQUEST_ID)
    bundle["directory"]["mode"] = "0777"
    assert diagnostics.diagnose(bundle)["finding"] == "insufficient_evidence"


def test_previewed_bytes_are_exported_after_approval(monkeypatch, capsys, tmp_path):
    simulate_observations(monkeypatch)
    monkeypatch.setattr(sys, "stdin", io.StringIO("y\n"))
    target = tmp_path / "preview.bundle.json"
    assert diagnostics.main(["collect", REQUEST_ID, "--output", str(target)]) == 0
    preview = capsys.readouterr()
    assert target.read_text(encoding="utf-8") == preview.out
    assert SECRET not in preview.out and SECRET not in preview.err

    # Analysis must still work without Docker or a reachable service.
    result = subprocess.run([sys.executable, "diagnostics.py", "diagnose", str(target)],
                            capture_output=True, text=True, check=True,
                            env={**os.environ, "PATH": ""})
    assert json.loads(result.stdout)["finding"] == "ownership_mismatch"


def test_declining_an_export_leaves_no_file(monkeypatch, capsys, tmp_path):
    simulate_observations(monkeypatch)
    monkeypatch.setattr(sys, "stdin", io.StringIO("n\n"))
    target = tmp_path / "declined.bundle.json"
    assert diagnostics.main(["collect", REQUEST_ID, "--output", str(target)]) == 0
    assert not target.exists()
    assert json.loads(capsys.readouterr().out)["version"] == 1
