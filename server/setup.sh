#!/bin/sh
# Install PQM's database, its HTTPS front and its backup on this server. Run as root. Safe to repeat.
#   setup.sh install HOSTNAME   everything except data, which copy.sh brings in. HOSTNAME needs the parent domain's wildcard certificate
#   setup.sh update    newer PostgREST and FastMCP, going back to the old ones if the new ones do not answer
#   setup.sh test      security_test.py against the installed service
#   setup.sh key ...   machine.py, for example: key add mac pqm_collector
# It adds a database, system users, units and one nginx site, all named pqm. It edits no existing file.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
passwords=/var/lib/postgresql/.pgpass
[ "${1:-}" != install ] || [ -z "${2:-}" ] || { mkdir -p /etc/pqm && echo "$2" >/etc/pqm/host; }
host=$(cat /etc/pqm/host 2>/dev/null || true)
settings="PQM_HOST=$host PQM_JWT_SECRET=/etc/pqm/jwt-secret"

as_postgres() { (cd / && sudo -H -u postgres "$@"); }

fetch() {
    release=$(mktemp -d /opt/pqm/release.XXXX)
    chmod 755 "$release"
    url=$(curl -fsSL https://api.github.com/repos/PostgREST/postgrest/releases/latest |
        grep -o "https://[^\"]*linux-static-$(uname -m | tr _ -)\.tar\.xz")
    curl -fsSL "$url" | tar -xJ -C "$release"
    python3 -m venv "$release/venv"
    "$release/venv/bin/pip" install -q fastmcp 'psycopg[binary]'
}

use() {  # RELEASE. Both services must refuse a caller without a key, which proves that they are up.
    ln -sfn "$1/postgrest" /opt/pqm/postgrest
    ln -sfn "$1/venv" /opt/pqm/venv
    systemctl restart pqm-api pqm-connector
    for service in "pqm-api/api.sock rpc/record" "pqm-connector/connector.sock mcp"; do
        code=$(curl -s -o /dev/null -w '%{http_code}' --retry 20 --retry-delay 1 --retry-all-errors -X POST \
            --unix-socket "/run/${service% *}" "http://localhost/${service#* }" || true)
        [ "$code" = 401 ] || { echo "${service% *} answered $code" >&2; return 1; }
    done
}

update() {
    old=$(dirname "$(readlink /opt/pqm/postgrest || echo /none)")
    fetch
    if use "$release"; then
        [ "$old" = / ] || rm -rf "$old"
    else
        [ "$old" = / ] || { use "$old" && rm -rf "$release"; }
        exit 1
    fi
}

install_all() {
    apt-get install -y python3-venv curl xz-utils rclone
    mkdir -p /opt/pqm/server /etc/pqm
    [ "$here" = /opt/pqm/server ] || cp -r "$here/." /opt/pqm/server/
    install -d -o postgres -g postgres -m 700 /var/backups/pqm
    as_postgres psql -Xq -v ON_ERROR_STOP=1 -o /dev/null -d postgres -f /opt/pqm/server/roles.sql
    umask 077
    touch "$passwords" && chown postgres:postgres "$passwords"
    for pair in gateway:api agent:connector backup:backup; do
        role=pqm_${pair%:*} env=/etc/pqm/${pair#*:}.env
        grep -q ":$role:" "$passwords" && continue
        password=$(openssl rand -hex 32)
        printf "set log_statement = 'none'; alter role %s password '%s';" "$role" "$password" |
            as_postgres psql -Xq -v ON_ERROR_STOP=1 -d postgres
        echo "*:*:*:$role:$password" >>"$passwords"
        [ "$role" = pqm_backup ] || echo "PGPASSWORD=$password" >>"$env"
    done
    [ -f /etc/pqm/jwt-secret ] || openssl rand -hex 32 | tr -d '\n' >/etc/pqm/jwt-secret
    chown root:postgres /etc/pqm /etc/pqm/jwt-secret && chmod 750 /etc/pqm && chmod 640 /etc/pqm/jwt-secret
    grep -q PQM_AGENT_KEY /etc/pqm/connector.env || echo "PQM_AGENT_KEY=$(openssl rand -hex 32)" >>/etc/pqm/connector.env
    [ -f /etc/pqm/backup.env ] || echo PQM_BACKUPS=/var/backups/pqm >/etc/pqm/backup.env
    umask 022
    for user in pqm-api pqm-connector; do id "$user" >/dev/null 2>&1 || useradd --system --shell /usr/sbin/nologin "$user"; done
    cp /opt/pqm/server/units/* /etc/systemd/system/
    systemctl daemon-reload
    systemctl enable pqm-api pqm-connector
    update
    sed "s/pqm\.example\.org/$host/; s#/live/example\.org/#/live/${host#*.}/#" /opt/pqm/server/nginx.conf >/etc/nginx/sites-available/pqm
    ln -sfn /etc/nginx/sites-available/pqm /etc/nginx/sites-enabled/pqm
    nginx -t || { rm /etc/nginx/sites-enabled/pqm; exit 1; }
    systemctl reload nginx
    systemctl enable --now pqm-backup.timer pqm-update.timer
}

case "${1:-}" in
install)
    [ -n "$host" ] || { echo "Which hostname?" >&2; exit 2; }
    install_all ;;
update) update ;;
test)
    as_postgres env $settings PQM_BACKUPS=/var/backups/pqm PQM_LOGS="$(ls -t /var/log/postgresql/*.log | head -1)" \
        python3 /opt/pqm/server/security_test.py ;;
key)
    shift
    as_postgres env $settings python3 /opt/pqm/server/machine.py "$@" ;;
*) sed -n '2,8p' "$0"; exit 2 ;;
esac
