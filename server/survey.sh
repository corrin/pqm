#!/bin/sh
# What the plan assumes about the server, read from the server. Changes nothing. Run as root:
#   ssh HOST 'sudo sh -s' <server/survey.sh
# Prints names, sizes and settings of other tenants' databases, and none of their contents.
q() { (cd / && sudo -u postgres psql -XAt -F ' ' -c "$1"); }
echo "== host"; . /etc/os-release; echo "$PRETTY_NAME $(uname -m)"; nproc; free -h; df -h / /var/lib/postgresql /var/backups; uptime
echo "== postgres"; q 'select version()'; pg_dump --version; pg_lsclusters
q "select name, setting from pg_settings where name in ('listen_addresses','port','max_connections','shared_buffers','ssl','password_encryption',
   'log_statement','log_min_duration_statement','log_min_error_statement','logging_collector','data_checksums','archive_mode') order by 1"
q "select type, database, user_name, auth_method from pg_hba_file_rules order by rule_number"
echo "== databases: name, size, open to everyone"
q "select datname, pg_size_pretty(pg_database_size(oid)), exists(select from aclexplode(coalesce(datacl, acldefault('d', datdba))) where grantee = 0 and privilege_type = 'CONNECT') from pg_database"
echo "== superusers and logins"; q "select rolname, rolsuper, rolconnlimit from pg_roles where rolcanlogin"
q "select 'connections in use ' || count(*) from pg_stat_activity"
q "select name || ' available ' || default_version from pg_available_extensions where name = 'btree_gist'"
echo "== exposure"; ss -ltnH | awk '{print $4}' | sed 's/.*:/port /' | sort | uniq -c; ufw status verbose; iptables -C INPUT -j ufw-before-input && echo "ufw is in force"
echo "== web"; nginx -v; ls /etc/nginx/sites-enabled; certbot certificates 2>/dev/null | grep -E 'Name|Domains|Expiry'
systemctl list-timers --no-pager | grep -E 'certbot|backup|apt'; journalctl -u certbot -n 5 --no-pager -o cat
echo "== patching"; systemctl is-enabled unattended-upgrades; apt list --upgradable 2>/dev/null | wc -l; ls /var/run/reboot-required 2>/dev/null
echo "== disk encryption"; lsblk -o NAME,TYPE,FSTYPE,SIZE
echo "== would pqm collide"; id pqm-api; ls -d /opt/pqm /etc/pqm
