"""Collect and analyse the deployment lab's synthetic evidence."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


DEFAULT_URL = "http://127.0.0.1:18054"
REQUEST_ID = re.compile(r"[0-9a-f]{32}")
JOB_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
UID_MAX = 2**32 - 2


def request_json(url, payload=None):
    if payload is None:
        request = Request(url)
    else:
        request = Request(url, json.dumps(payload).encode("utf-8"), {"Content-Type": "application/json"})
    try:
        response = urlopen(request, timeout=5)
    except HTTPError as error:
        response = error
    except (URLError, TimeoutError):
        return None, None

    with response:
        try:
            body = json.loads(response.read(32 * 1024))
        except (ValueError, OSError):
            body = None
        return response.code, body


def docker_output(compose, *arguments):
    try:
        result = subprocess.run([*compose, *arguments], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=15, check=True)
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout


def json_records(raw):
    try:
        groups = [json.loads(raw)]
    except ValueError:
        groups = []
        for line in raw.splitlines():
            try:
                groups.append(json.loads(line))
            except ValueError:
                continue
    for group in groups:
        if isinstance(group, dict):
            yield group
        elif isinstance(group, list):
            yield from (item for item in group if isinstance(item, dict))


def valid_uid(value):
    return type(value) is int and 0 <= value <= UID_MAX


def uid_values(text):
    if not re.fullmatch(r"[0-9]{1,10} [0-9]{1,10}", text):
        return None
    values = tuple(map(int, text.split()))
    return values if all(map(valid_uid, values)) else None


def collect(compose, base_url, request_id):
    ps = docker_output(compose, "ps", "-a", "--format", "json", "app")
    service = next((row for row in json_records(ps) if row.get("Service") == "app"), {})
    state = service.get("State")
    health = service.get("Health")
    health_http, _ = request_json(base_url + "/healthz")
    observed = docker_output(compose, "exec", "-T", "app", "sh", "-c",
                             "id -u && id -g && { stat -c '%u %g %a' /data/jobs || true; }").splitlines()
    runtime = None
    if len(observed) >= 2 and (ids := uid_values(" ".join(observed[:2]))) is not None:
        runtime = {"uid": ids[0], "gid": ids[1]}
    directory = None
    if len(observed) == 3:
        fields = observed[2].rsplit(" ", 1)
        if len(fields) == 2 and re.fullmatch(r"[0-7]{3,4}", fields[1]) and (ids := uid_values(fields[0])) is not None:
            directory = {"owner_uid": ids[0], "owner_gid": ids[1], "mode": fields[1].zfill(4)}

    selected_error = None
    logs = docker_output(compose, "logs", "--no-color", "--no-log-prefix", "--tail", "100", "app")
    for event in json_records(logs):
        if (REQUEST_ID.fullmatch(request_id) and event.get("requestId") == request_id and
                event.get("event") == "job_save_failed" and event.get("operation") == "save_job" and
                event.get("code") == "permission_denied"):
            selected_error = {"request_id": request_id, "operation": "save_job", "code": "permission_denied"}
            break

    return {
        "version": 1,
        "service": {
            "state": state if state in ("running", "exited", "created", "restarting", "paused", "dead") else None,
            "health": health if health in ("starting", "healthy", "unhealthy") else None,
            "health_http": health_http,
        },
        "runtime": runtime,
        "directory": directory,
        "save_error": selected_error,
    }


def diagnose(bundle):
    if not isinstance(bundle, dict) or type(bundle.get("version")) is not int or bundle["version"] != 1:
        return {"finding": "insufficient_evidence", "detail": "Supply a version 1 evidence bundle."}
    service, runtime, directory, error = (bundle.get(key) for key in ("service", "runtime", "directory", "save_error"))
    if (all(isinstance(item, dict) for item in (service, runtime, directory, error)) and
            service.get("state") == "running" and service.get("health_http") == 200 and
            valid_uid(runtime.get("uid")) and valid_uid(runtime.get("gid")) and
            valid_uid(directory.get("owner_uid")) and valid_uid(directory.get("owner_gid")) and
            directory.get("mode") == "0700" and runtime["uid"] not in (0, directory["owner_uid"]) and
            error.get("operation") == "save_job" and error.get("code") == "permission_denied" and
            isinstance(error.get("request_id"), str) and REQUEST_ID.fullmatch(error["request_id"])):
        return {
            "finding": "ownership_mismatch",
            "detail": f"UID {runtime['uid']} cannot write to the private jobs directory owned by UID "
                      f"{directory['owner_uid']}. The correlated save reported permission_denied.",
        }
    return {
        "finding": "insufficient_evidence",
        "detail": "Confirm service health, runtime identity, directory ownership and mode, and the correlated save error.",
    }


def render(value):
    return json.dumps(value, indent=2, sort_keys=True) + "\n"


def local_url(value):
    parsed = urlsplit(value)
    if (parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or parsed.username is not None or
            parsed.path not in ("", "/") or parsed.query or parsed.fragment or parsed.port is None):
        raise argparse.ArgumentTypeError("Use a loopback URL such as http://127.0.0.1:18054.")
    return value.rstrip("/")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wsl", action="store_true", help="Run Docker through wsl.exe.")
    parser.add_argument("--project-name", help="Compose project to inspect.")
    parser.add_argument("--base-url", type=local_url, default=DEFAULT_URL)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("health", help="Check the liveness endpoint.")
    save = commands.add_parser("save", help="Send an actual save request.")
    save.add_argument("id")
    save.add_argument("title")
    read = commands.add_parser("read", help="Read a persisted job.")
    read.add_argument("id")
    collection = commands.add_parser("collect", help="Preview a correlated support bundle.")
    collection.add_argument("request_id")
    collection.add_argument("--output", type=Path, help="Offer to write the preview to a new JSON file.")
    offline = commands.add_parser("diagnose", help="Find a cause from a saved bundle offline.")
    offline.add_argument("bundle", type=Path)
    options = parser.parse_args(argv)

    if options.command == "diagnose":
        try:
            bundle = json.loads(options.bundle.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            bundle = None
        result = diagnose(bundle)
        print(render(result), end="")
        return 0 if result["finding"] == "ownership_mismatch" else 2

    if options.command == "collect":
        if not REQUEST_ID.fullmatch(options.request_id):
            parser.error("Use the requestId from the failed save.")
        compose = (["wsl.exe"] if options.wsl else []) + ["docker", "compose"]
        if options.project_name:
            compose.extend(["--project-name", options.project_name])
        preview = render(collect(compose, options.base_url, options.request_id))
        print(preview, end="", flush=True)
        if options.output:
            print("Export the preview to a new file? [y/N]", file=sys.stderr, flush=True)
            if sys.stdin.readline().strip().lower() == "y":
                try:
                    with options.output.open("x", encoding="utf-8", newline="\n") as target:
                        target.write(preview)
                except OSError:
                    print("Could not create the bundle file. Use a new path in a writable directory.", file=sys.stderr)
                    return 1
        return 0

    if options.command != "health" and not JOB_ID.fullmatch(options.id):
        parser.error("Job IDs use lowercase letters, numbers and hyphens.")
    if options.command == "health":
        status, body = request_json(options.base_url + "/healthz")
    elif options.command == "save":
        status, body = request_json(options.base_url + "/jobs", {"id": options.id, "title": options.title})
    else:
        status, body = request_json(options.base_url + "/jobs/" + options.id)
    print(render({"http_status": status, "body": body}), end="")
    return 0 if status == (201 if options.command == "save" else 200) else 1


if __name__ == "__main__":
    raise SystemExit(main())
