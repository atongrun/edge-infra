# Maintaining existing hosts

Run commands from a reviewed checkout under root control. Use the installed
CLI when it contains the same revision. The server checks cannot establish
client reachability. Always test from an independent client.

## What the commands check

- `sudo edge-infra doctor` checks a managed installation through its health
  command. On a supported legacy host it checks systemd units, running
  binaries, the hopping redirect, nginx, edge certificate lifetime, traffic
  accounting, registered sidecars and the subscription recovery chain.
- `sudo edge-infra subscription` reports the published order and verifies
  file digests. It never prints a subscription link. The base manifest
  continues to protect immutable files. A replacement subscription is
  accepted only when every overlay baseline and current digest matches.
- `sudo edge-infra upgrade preflight` checks the legacy regular-file
  sing-box layout. A new symlink installation is deliberately excluded.
  See [upgrade procedure](resilience-upgrade-plan.md) before any change.
  The actual upgrade, commit and rollback subcommands still require
  `--yes`. Commit checks the executable of every participating live process.

## Adopting a six-node legacy deployment

Do not run the fresh installer. Use the separate legacy services for HY2,
Trojan, Reality and Extra with the legacy hopping table, a working traffic
timer and certbot. Python 3 and the Ubuntu `python3-yaml` package are
required for adoption. Keep a private copy of the complete host recovery
material and the previous CLI files before replacing maintenance tools.

From the reviewed checkout, preview first.

```bash
sudo ./bin/edge-infra adopt
```

The preview checks directories before planning any writes. The registration
and maintenance snapshot directories must be real root-owned directories
with mode 0700. If absent, their parent must be trusted and writable by
root. Check existing ownership and usage before changing permissions.

The command checks the existing Reality and Extra state, private recovery
files and operator-owned live subscription. Supported live directories are
`/var/www/sub`, `/var/www/subscription` and `/var/www/edge-infra-subscription`.
A stale shared digest must match a private prior subscription snapshot
under the Cloudflare overlay backup directory. Only removal of the known
optional XHTTP entries and the two documented six-node orders are allowed.
All retained node definitions and non-order policy must match. A changed
endpoint, credential, filter or unknown node requires manual review.

After reviewing a successful preview, run the following from that checkout.

```bash
sudo ./bin/edge-infra adopt --yes
sudo ./bin/edge-infra doctor
sudo ./bin/edge-infra subscription
```

This transaction records the four-node Reality digest and the live Extra
digest separately. It adds a registration marker and retains the original
metadata. It does not replace the served file, restart services, install
software, rotate credentials or edit the firewall. Repeating adoption on
an already matching installation verifies the current state.

Keep the checkout available, or deploy the CLI, its companion scripts and
pins as a single reviewed version under `/usr/local/lib/edge-infra/project`.
If deploying, install `bin/edge-infra` in `/usr/local/sbin` and update both
standalone overlay CLIs together. Verify with a new management session.
Never copy a host's state into the repository.

## Snapshot and restore boundaries

```bash
sudo edge-infra backup
sudo edge-infra restore SNAPSHOT
sudo edge-infra restore SNAPSHOT --yes
```

Use the identifier printed by backup or adoption in place of SNAPSHOT.
A snapshot includes the two overlay state files and registration marker
when present. It is stored under `/var/backups/edge-infra-maintenance`.
Restore checks ownership, file permissions, hashes, the current subscription
and unrelated state fields before writing. It creates a new safety snapshot
first. Restoring pre-adoption metadata deliberately brings back the prior
registration status and possibly a drift warning. It cannot restore deleted
node configurations, credentials, a VPS or a different subscription revision.
Use the original overlay recovery files for those operations.

If a staged Extra publication fails its post-publication checks, the prior
file and state are restored and the candidate is retained for a retry.
After an abrupt power loss, inspect private publication snapshots and the
current file digests before retrying. The normal exit handler cannot run
during a power loss.
