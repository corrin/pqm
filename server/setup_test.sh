#!/bin/sh
# Run setup.sh, copy.sh, the backup and the attacks in a throwaway Ubuntu container with systemd, as on the server.
# It tests what is committed, because that is what gets installed. Needs podman.
#   git archive HEAD | sh server/setup_test.sh
set -eu
name=pqm-setup-test
trap 'podman rm -f "$name" >/dev/null 2>&1 || true' EXIT
podman rm -f "$name" >/dev/null 2>&1 || true
printf '%s\n' 'FROM docker.io/library/ubuntu:24.04' \
    'RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y systemd sudo openssl ca-certificates curl nginx postgresql git' \
    'CMD ["/lib/systemd/systemd"]' | podman build -q -t "$name" - >/dev/null
podman run -d --name "$name" --systemd=always "$name" >/dev/null
podman exec -i "$name" sh -c 'mkdir /src && tar -x -C /src'
podman exec -i "$name" sh -eu <<'INSIDE'
systemctl is-system-running --wait >/dev/null || true
host=pqm.example.net live=/etc/letsencrypt/live/example.net
echo "$(hostname -I | cut -d' ' -f1) $host" >>/etc/hosts
mkdir -p "$live"
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=$host" -addext "subjectAltName=DNS:$host" \
    -keyout "$live/privkey.pem" -out "$live/fullchain.pem" 2>/dev/null
cp "$live/fullchain.pem" /usr/local/share/ca-certificates/pqm.crt && update-ca-certificates >/dev/null 2>&1
sed -i 's/^local  *all  *all  *peer/local all all scram-sha-256/' /etc/postgresql/*/main/pg_hba.conf
systemctl reload postgresql
pg() { (cd / && sudo -H -u postgres "$@"); }
cd /src
pg psql -Xqc 'create database neondb' -c 'create role tenant login' -c 'create database tenant owner tenant' -c 'revoke all on database tenant, neondb from public'
for f in chatlog outcomes schema ids activity chat_reviews review_context purpose collector reconcile events source_words \
         review_day live review_output chat_sync followup morning_log integration_health; do
    sed "s/{{neon_host}}/'ep-test.example.neon.tech'/; s/{{\([a-z_]*\)}}/'example-\1'/g" "$f.sql"
done >/tmp/source.sql
pg psql -Xq -v ON_ERROR_STOP=1 -o /dev/null -d neondb </tmp/source.sql
pg psql -Xq -v ON_ERROR_STOP=1 -o /dev/null -d neondb <server/test_rows.sql
echo "== install"; server/setup.sh install "$host" >/tmp/install.log 2>&1 || { tail -30 /tmp/install.log; journalctl -n 40 --no-pager; exit 1; }
echo "== copy"; pg /opt/pqm/server/copy.sh dbname=neondb
echo "== a key"; /opt/pqm/server/setup.sh key add mac pqm_collector | sed 's/:[^@/]*@/:.../'; /opt/pqm/server/setup.sh key list
echo "== the backup unit"; systemctl start pqm-backup && ls /var/backups/pqm | wc -l
echo "== the update unit"; systemctl start pqm-update && ls -d /opt/pqm/release.* | wc -l
echo "== a bad update goes back"
printf '#!/bin/sh\n/usr/bin/tar "$@"; for last; do :; done; echo exit 1 >"$last/postgrest"\n' >/usr/local/bin/tar; chmod +x /usr/local/bin/tar
if systemctl start pqm-update 2>/dev/null; then echo "a broken release was accepted"; exit 1; fi
rm /usr/local/bin/tar; systemctl is-active pqm-api; ls -d /opt/pqm/release.* | wc -l
echo "== install again"; server/setup.sh install >/tmp/install.log 2>&1 || { tail -30 /tmp/install.log; exit 1; }
echo "== survey"; sh server/survey.sh 2>&1 | grep -E '^==|password_encryption|ufw' | head -20
echo "== private files"; stat -c '%A %U:%G %n' /etc/pqm /etc/pqm/* /var/lib/postgresql/.pgpass /run/pqm-api/api.sock /run/pqm-connector/connector.sock
systemctl --failed --no-legend
echo "== attack it"; /opt/pqm/server/setup.sh test
INSIDE
