# PQM's own database server

PQM's database is one database in a Postgres server that other work shares. Collectors reach it over HTTPS on port 443. Postgres itself is not reachable from the internet.

| Caller | Way in | May do |
| - | - | - |
| Collectors and prompt hooks | `/rpc/`, PostgREST, one key per machine | Call the functions in its key's group. No table access |
| Claude's scheduled tasks | `/mcp`, one `run_sql` tool, one key | Read, add and update rows. No deletes or table changes |
| You | `sudo -u postgres psql pqm` on the server | Everything |

[roles.sql](roles.sql) defines every role and grant.

## Install

On the server, from a checkout: `sudo server/setup.sh install pqm.example.org`, with the real hostname. It is safe to repeat. Then set `PQM_REMOTE` and `RCLONE_CONFIG` in `/etc/pqm/backup.env` to an rclone remote of type `crypt`, and run `sudo systemctl start pqm-backup`. Keep a copy of the crypt password off the server: without it the off-site backups cannot be read.

Add Claude's connector at `https://pqm.example.org/mcp` with an API key sent as `Authorization: Bearer`. The key is `PQM_AGENT_KEY` in `/etc/pqm/connector.env`.

## Keys

```sh
sudo /opt/pqm/server/setup.sh key add mac pqm_collector
sudo /opt/pqm/server/setup.sh key add pc pqm_collector pqm_prompts
sudo /opt/pqm/server/setup.sh key list
sudo /opt/pqm/server/setup.sh key remove machine_mac_1a2b3c
```

Put the printed line in that machine's `config.json` as `key`, and the hostname in its `profile.json` as `database_host`. A removed key stops on its next request.

To replace Claude's key, change `PQM_AGENT_KEY`, run `sudo systemctl restart pqm-connector`, then remove the connector and add it again.

## Copy a database in

Put the source's owner login in `~postgres/.pg_service.conf` under `[neon]`, mode 0600, with `sslmode=verify-full` and `sslrootcert=system`. Then, as postgres:

```sh
/opt/pqm/server/copy.sh service=neon
/opt/pqm/server/compare.sh service=neon dbname=pqm
```

`copy.sh` refuses to run if pqm already has tables. To start again, drop the `pqm` database and run `roles.sql`. `compare.sh` prints `same` or each table, sequence, function or constraint that differs. Delete the service file afterwards.

## Change tables or functions

Run the SQL as the owner, then the grants:

```sh
sudo -u postgres psql -v ON_ERROR_STOP=1 -d pqm -c 'set role pqm' -f change.sql
sudo -u postgres psql -Xq -v ON_ERROR_STOP=1 -d postgres -f /opt/pqm/server/roles.sql
```

A function that a key should call also needs its name in `roles.sql`.

## Backups

`pqm-backup.timer` dumps the database every hour, and keeps two days of hourly dumps and a year of midnight ones. Each success is a scan with source `backup`. To restore the newest dump into a scratch database and compare it with the live one:

```sh
sudo systemctl start pqm-backup
sudo -u postgres env PQM_BACKUPS=/var/backups/pqm /opt/pqm/server/restore_check.sh
```

## Tests

| Command | Checks |
| - | - |
| `sh server/test.sh [SOURCE_VERSION] [SERVER_VERSION]` | The copy, the collectors' own code and the attacks, with invented rows in throwaway clusters |
| `git archive HEAD \| sh server/setup_test.sh` | `setup.sh` and its units, in a throwaway container |
| `sudo /opt/pqm/server/setup.sh test` | The attacks against the installed server. It adds and removes its own keys and makes one backup |
| `PQM_HOST=pqm.example.org python3 server/security_test.py Outside` | What a stranger can reach, from any other machine |
