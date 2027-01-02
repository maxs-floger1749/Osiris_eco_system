# Deploying the Brain

The Brain builds into one file, `osiris-brain-<version>.pyz`, that contains the
whole orchestration core. The same artifact serves the HTTP API, drains queues,
runs the simulation and verifies its own release, so a host needs Python 3.10+
and nothing else for the worker role.

## Build and verify

```
python -m implementations.brain --offline build --out dist
python -m implementations.brain --offline verify-release --dir dist
python -m implementations.brain --offline deploy-check --dir deploy
```

`build` writes the bundle plus `dist/manifest.json` (sha256 of the bundle and of
every packaged module, the git commit and whether the bundle passed its own
simulation). `verify-release` recomputes the hashes and runs the bundle's own
`simulate`, so a release is accepted only when the artifact ran. Builds are
reproducible: the same sources produce byte-identical bundles.

## Install

```
install -d -o root -g osiris -m 0750 /opt/osiris /var/lib/osiris /etc/osiris
install -o root -g osiris -m 0640 dist/osiris-brain-*.pyz /opt/osiris/osiris-brain.pyz
install -o root -g osiris -m 0644 deploy/*.service /etc/systemd/system/
install -o root -g osiris -m 0600 deploy/brain.env.example /etc/osiris/brain.env
$EDITOR /etc/osiris/brain.env          # set OSIRIS_BRAIN_TOKEN and the allowed kinds
systemctl daemon-reload
systemctl enable --now osiris-brain-server.service
systemctl enable --now osiris-brain-worker@demo.service
```

The worker unit is a template: `%i` is the project it drains, so one instance
per project is `osiris-brain-worker@<project>.service`.

## Stopping and recovering

- `touch /run/osiris/stop` asks every worker instance to finish the cycle it is
  in and exit with `reason: stopped` in the audit log. `rm /run/osiris/stop`
  clears the brake. `systemctl stop` sends SIGTERM, which the loop treats the
  same way; a task that is mid-flight keeps its lease and is recovered by the
  next start once the lease expires.
- Both units are `Type=notify` with `WatchdogSec=120`: the process sends
  `READY=1` once it is up and `WATCHDOG=1` from each cycle of the loop, so a
  process that is alive but wedged stops reporting and systemd restarts it.
  `STOPPING=1` marks a clean exit. Without `NOTIFY_SOCKET` (a terminal run) the
  calls are silent no-ops, so the same code path is used everywhere.
- Each start is bounded (`--seconds 3300`), so a run ends before the hour even
  if the queue never empties; `Restart=on-failure` restarts it only when it
  failed, and `StartLimitBurst` stops a crash loop from hammering the database.
- The worker refuses to run kinds outside `OSIRIS_ALLOWED_KINDS`; out-of-scope
  tasks stay queued and cost no attempt, and the run records
  `stop_reason: kind_not_approved`.

## Upgrade and rollback

```
python -m implementations.brain --db /var/lib/osiris/brain.db backup --dest /var/backups/osiris/brain-$(date +%F).db
python -m implementations.brain --offline build --out dist
python -m implementations.brain --offline verify-release --dir dist
systemctl stop osiris-brain-worker@demo.service osiris-brain-server.service
install -o root -g osiris -m 0640 dist/osiris-brain-*.pyz /opt/osiris/osiris-brain.pyz.new
mv /opt/osiris/osiris-brain.pyz /opt/osiris/osiris-brain.pyz.prev
mv /opt/osiris/osiris-brain.pyz.new /opt/osiris/osiris-brain.pyz
systemctl start osiris-brain-server.service osiris-brain-worker@demo.service
```

Rollback is the same sequence with `.prev`. After any upgrade run
`python /opt/osiris/osiris-brain.pyz --db /var/lib/osiris/brain.db reconcile`
and require exit 0: it re-reads the audit log, checks the hash chain against the
stored head and compares the replayed state with the tables.

## What this deployment does not do

- No reverse proxy is included; the server binds loopback. TLS can be terminated
  by the server itself: add `--https-cert /etc/osiris/tls/cert.pem --https-key
  /etc/osiris/tls/key.pem` to `ExecStart` (key mode 600, or it refuses to start),
  or keep a proxy you trust in front.
- No container image is shipped or tested; the units are the tested path.
- Multi-host operation is not proven: SQLite plus one worker per project is the
  supported shape.
