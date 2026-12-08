# Customer Deployment Diagnostics Kit

A synthetic Linux container upgrade leaves the service healthy but unable to save jobs. A Python CLI previews a shareable evidence bundle and diagnoses the ownership mismatch offline. The runbook repairs the named volume and verifies that both the original and new jobs remain readable.

The sample uses ASP.NET Core 10 and Docker Compose. The baseline and upgrade use the same service image with different runtime UIDs. The incident's data, request details and deliberately seeded secret are synthetic.

## Run locally

Install Python 3.10 or later and Docker with Linux containers and Compose v2. Run from the checkout root. The service binds to loopback port 18054, and its files live on a Docker named volume.

- [Two-minute walkthrough](docs/walkthrough.md)
- [Recovery runbook](docs/runbook.md)

On Windows with Docker in WSL, run the Compose commands as `wsl.exe docker compose …` in PowerShell. Run the Python CLI from the checkout with `python` or `py`. Place `--wsl` before `collect` to give the collector access to Docker through WSL. The `save`, `read`, and `health` commands use HTTP on loopback, and `diagnose` reads a file.

## Run the tests

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

On Windows when using WSL for Docker, set `$env:LAB_DOCKER = 'wsl'` in PowerShell before running pytest. Use a virtual environment if your Python installation disallows global package installs.

The tests cover correlated error selection, preview and export approval, synthetic secret exclusion and insufficient evidence. The Compose test uses its own disposable project and volume. It verifies the baseline save, a healthy upgrade with a failed save, offline diagnosis, and recovery. After the repaired service is recreated, both the pre-upgrade job and the new job must still be readable. GitHub Actions runs the same checks.
