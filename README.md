# Card Optimization on IBM Planning Analytics as a Service

Proof of concept: native PA forecast, feasible supplier purchasing, lower inventory, lower total
relevant cost. All eight phases are built. Every script that writes to the server is dry-run by
default and needs `--apply` plus an approved target database. Nothing is ever deleted.

See [`card-optimization-pa-plan.md`](card-optimization-pa-plan.md) for the full plan and
[`PROJECT_STATUS.md`](PROJECT_STATUS.md) for progress and the decision log.

| Need | Read |
|---|---|
| Does it work? What is open? | [`docs/validation_report.md`](docs/validation_report.md) |
| Deploy, back up, clean up, limitations, troubleshooting | [`docs/deployment_guide.md`](docs/deployment_guide.md) |
| Run the client demo | [`docs/demo_script.md`](docs/demo_script.md) |
| Hands-on lab | [`docs/techzone_lab.md`](docs/techzone_lab.md) |

## Prerequisites

- Python 3.14 (developed on 3.14.7)
- Access to a Planning Analytics as a Service tenant and the database named in your config (PA101)
- A PA API key

## Find your region host and tenant ID

Open Planning Analytics Workspace in a browser. The address looks like
`https://<region>.planninganalytics.saas.ibm.com/<TenantId>/...`.

- `<region>.planninganalytics.saas.ibm.com` is `PA_HOST`
- `<TenantId>` is `PA_TENANT_ID`

## Generate an API key

Profile menu, **Manage API Keys**, **Generate key**. The key is shown once. Copy it straight into
your local `.env`. Never paste it in chat, tickets or commits.

## Set up

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env        # then edit .env; it is git-ignored
```

Edit `.env` and set `PA_HOST`, `PA_TENANT_ID`, `PA_DATABASE`, `PA_API_KEY`. Keep `PA_USER=apikey`.
Alternatively set `PA_BASE_URL` to the full
`https://<host>/api/<tenant>/v0/tm1/<database>/` URL. Optional non-secret overrides can go in
`config/environment.yaml` (copy from `config/environment.example.yaml`).
Precedence: process environment, then `.env`, then the YAML file.

## Run the connectivity test

```bash
.venv/bin/python scripts/connect.py                  # version, cubes, dimensions
.venv/bin/python scripts/connect.py --include-control   # also } control objects
.venv/bin/python scripts/connect.py --probe             # plus read-only capability probe
.venv/bin/python scripts/connect.py --verbose           # redacted diagnostic logging
```

Expected output (illustrative):

```
Connection OK (read-only)
  Database       : PA101
  Product version: 12.x.x
  Cubes (n, control objects hidden):
    - ...
  Dimensions (n, control objects hidden):
    - ...
  Existing CO_ objects: 0 cube(s), 0 dimension(s)
```

The probe reports the session's user and groups and whether each read worked. Its
"project-object creation" line is an inference from group membership only; nothing is created to
test it, so treat "unknown" and "unlikely" as "ask the database administrator".

## Errors and exit codes

| Exit | Class | Typical cause |
|---|---|---|
| 0 | OK | |
| 1 | Unexpected | Anything unclassified. Re-run with `--verbose`. |
| 2 | Configuration | Missing or placeholder value, non-HTTPS URL, wrong host domain, `PA_USER` not `apikey` |
| 3 | Authentication (401) | Wrong, revoked or expired API key |
| 4 | Permission (403) | The key's user or role cannot read this object |
| 5 | Not found (404) | Wrong region host, tenant ID or database name |
| 6 | Network | Timeout, DNS failure, VPN or proxy problem, non-JSON gateway response |
| 7 | TLS | Certificate verification failed. Verification is never disabled. |

Messages never contain secret values or raw server responses.

## Safe deployment scaffolding

[`src/co_pa/deploy_safety.py`](src/co_pa/deploy_safety.py) provides, for later phases:

- a dry-run-first gate (`check_write_allowed`) that blocks writes unless
  `approved_target_database` is set and equals the connected database
- a manifest of project-owned `CO_` objects (`results/manifest.json`)
- a guard that refuses to touch anything not in the manifest

It contains no remote write code. Phase 1 performs GET requests only.

## Development checks

```bash
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pytest
```

## Security notes

- `.env` and other secret files are git-ignored. Only `.env.example` (placeholders) is committed.
- TLS verification is always on; there is no option to turn it off.
- The API key is held in a masking `Secret` type and redacted from all output.
- All project-owned TM1 objects use the `CO_` prefix. Unrelated objects are never modified.
