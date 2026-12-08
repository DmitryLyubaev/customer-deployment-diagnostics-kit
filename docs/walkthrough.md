# Two-minute walkthrough

Before recording, build the baseline and create the first synthetic job. Start with a fresh lab volume. Run the commands from the repository root and use the [WSL variants](../README.md#run-locally) if needed.

```sh
docker compose up -d --build --wait
python diagnostics.py save pre-upgrade "Original dispatch job"
python diagnostics.py read pre-upgrade
```

The save returns `201` and the read returns `200`. Start the walkthrough when the baseline job is in place.

| Time | Show | Expected result |
| --- | --- | --- |
| 0:00 | `docker compose -f compose.yml -f compose.upgrade.yml up -d --wait app` | The app is recreated as UID 10002 and keeps its named volume. |
| 0:20 | `python diagnostics.py health`, then `python diagnostics.py save recovery-check "Recovery dispatch job"` | Health is `200`. Save is `503`, with `permission_denied` and a request ID. |
| 0:40 | `python diagnostics.py collect <request-id> --output upgrade.bundle.json`. Review the preview, then enter `y`. | The bundle shows runtime UID 10002, owner UID 10001 and mode `0700`, alongside the matched save error. |
| 1:00 | `python diagnostics.py diagnose upgrade.bundle.json` | Offline analysis reports `ownership_mismatch`. |
| 1:20 | Run the [repair and verification steps](runbook.md#repair-and-verify). | The same save returns `201`. After recreating the app, both reads return `200` and the expected jobs. |

Replace `<request-id>` with the failed save's `requestId`. With Docker in WSL, use `python diagnostics.py --wsl collect <request-id> --output upgrade.bundle.json`. Choose a new file name for each export.

To repeat the demo from scratch, run `docker compose -f compose.yml -f compose.upgrade.yml down --volumes` for this disposable lab, then run the baseline commands again. This deletes the lab's named volume. Use the `wsl.exe` prefix when running Compose through WSL.
