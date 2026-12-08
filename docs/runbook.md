# Runbook for a healthy service that cannot save

Use this runbook with the synthetic Compose lab. Its recovery target is the lab's dedicated `/data/jobs` directory on the `jobs` named volume.

## Confirm and collect

1. Run `python diagnostics.py health` and `python diagnostics.py save recovery-check "Recovery dispatch job"`. Record the failed save's request ID.
2. Run `python diagnostics.py collect <request-id> --output upgrade.bundle.json` with that ID. Review the displayed service status, runtime UID/GID, directory owner and mode, and matched save error. Enter `y` to export that preview. Use `python diagnostics.py --wsl collect …` if Docker runs through WSL.
3. Run `python diagnostics.py diagnose upgrade.bundle.json`. Proceed when it reports `ownership_mismatch`. If it reports `insufficient_evidence`, verify the service is up, repeat the failing save, and collect a new bundle with the new request ID.

The known incident shows HTTP `200` on health and `503` on save. Runtime UID 10002 differs from directory owner UID 10001, and mode `0700` gives access to the owner only. The bundle includes the correlated `permission_denied` error.

## Repair and verify

Run these commands from the checkout root. Prefix each Docker command with `wsl.exe` when using Docker in WSL.

```sh
docker compose -f compose.yml -f compose.upgrade.yml stop app
docker compose -f compose.yml -f compose.upgrade.yml run --rm --no-deps repair
docker compose -f compose.yml -f compose.upgrade.yml up -d --wait app
python diagnostics.py save recovery-check "Recovery dispatch job"
docker compose -f compose.yml -f compose.upgrade.yml up -d --force-recreate --wait app
python diagnostics.py read pre-upgrade
python diagnostics.py read recovery-check
```

The maintenance container changes ownership of the jobs directory and its JSON job files to UID/GID 10002. It preserves file contents and modes. The save must return `201` and both reads must return `200` with their original titles after recreation. If the save fails, collect a fresh bundle with its request ID. If a read fails, record the affected job ID and HTTP status.
