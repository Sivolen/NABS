#!/usr/bin/env bash
#
# NABS installer and updater. Safe to run again on an existing installation:
#   * config.py (the secrets, the DB settings) is created ONCE and never overwritten -
#     a new CREDENTIALS_ENCRYPTION_KEY would make every saved SSH password unreadable;
#   * the database and its data are never dropped or recreated;
#   * the nginx site is kept and replaced systemd units are backed up.
#
#   ./Install_v2.sh                  production: expects certs/cert.pem and certs/key.pem
#   ./Install_v2.sh --self-signed    TEST installation: creates a self-signed certificate
#   ./Install_v2.sh --skip-nginx     do not touch nginx (you publish the application yourself)
#
# The settings live in the Python module config.py (made from config_example.py);
# there is no YAML configuration.
#
# Optional environment: NABS_APP_DIR (default: the directory of this script),
# NABS_SERVICE_USER (default: nabs). The other NABS_* variables are test hooks.

set -euo pipefail
# The service account must be able to import root-installed dependencies.
umask 022
export PYTHONDONTWRITEBYTECODE=1

SELF_SIGNED=0
SKIP_NGINX=0
for argument in "$@"; do
    case "$argument" in
        --self-signed) SELF_SIGNED=1 ;;
        --skip-nginx) SKIP_NGINX=1 ;;
        -h | --help) sed -n '2,16p' "$0"; exit 0 ;;
        *) echo "Unknown option: $argument (see --help)" >&2; exit 2 ;;
    esac
done

APP_DIR="${NABS_APP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
SERVICE_USER="${NABS_SERVICE_USER:-nabs}"
SERVICE_GROUP="${NABS_SERVICE_GROUP:-$SERVICE_USER}"
SYSTEMD_DIR="${NABS_SYSTEMD_DIR:-/etc/systemd/system}"
NGINX_DIR="${NABS_NGINX_DIR:-/etc/nginx}"
CERT_FILE="$APP_DIR/certs/cert.pem"
KEY_FILE="$APP_DIR/certs/key.pem"

log() { echo "[$1] $2"; }
die() { echo "ERROR: $*" >&2; exit 1; }
# run with root rights (directly when we are root already)
priv() { if [[ $EUID -eq 0 ]]; then "$@"; else sudo "$@"; fi; }
# run as the unprivileged service user
as_service_user() {
    if [[ $EUID -eq 0 ]]; then runuser -u "$SERVICE_USER" -- "$@"; else sudo -u "$SERVICE_USER" "$@"; fi
}

[[ -f "$APP_DIR/config_example.py" && -f "$APP_DIR/scripts/nabs_setup.py" ]] ||
    die "$APP_DIR does not look like a NABS directory (config_example.py / scripts/ not found)"
cd "$APP_DIR"

# ---------------------------------------------------------------- 0. pre-flight checks
# Everything that can be checked before the first change is checked here, so a problem
# does not leave a half-installed system.
if [[ $SKIP_NGINX -eq 0 ]]; then
    if [[ -f "$CERT_FILE" && -f "$KEY_FILE" ]]; then
        :
    elif [[ -e "$CERT_FILE" || -e "$KEY_FILE" ]]; then
        die "Only one of $CERT_FILE and $KEY_FILE exists. Provide both, or remove the broken one."
    elif [[ $SELF_SIGNED -eq 0 ]]; then
        die "No certificate: $CERT_FILE and $KEY_FILE are missing. Put your certificate and key there, run with --self-signed for a test installation, or with --skip-nginx."
    fi
fi

# Never stop a legacy worker automatically during a device change.
legacy=(nabs-restore-worker.service nabs-scheduler.service nabs.target)
for unit in "${legacy[@]}" nabs.service; do
    if [[ -f "$SYSTEMD_DIR/$unit" || -L "$SYSTEMD_DIR/$unit" ]]; then
        state="$(priv systemctl show "$unit" -p ActiveState --value)" || die "Cannot check $unit"
        case "$state" in
            inactive|failed) ;;
            *) die "$unit is $state. Wait for backups/restores to finish and stop NABS before updating (docs/DEPLOYMENT.md)." ;;
        esac
    fi
done

# An existing deployment already has its system packages and Python environment.
updating=0
if [[ -f "$SYSTEMD_DIR/nabs.service" || -L "$SYSTEMD_DIR/nabs.service" ]]; then
    updating=1
    [[ -s config.py ]] || die "Existing service has no config.py. Restore its configuration and original encryption key before updating."
    if [[ "${NABS_SKIP_VENV:-0}" != 1 && ! -x venv/bin/python ]]; then
        die "Existing service has no usable venv/bin/python. Check the application directory and restore its environment."
    fi
fi

# ------------------------------------------------------------ 1. system packages
if [[ $updating -eq 0 && "${NABS_SKIP_PACKAGES:-0}" != 1 ]]; then
    log "1/11" "Fresh installation: installing system packages with apt (Ubuntu may restart services)..."
    packages=(python3 python3-venv postgresql git ca-certificates)
    if [[ $SKIP_NGINX -eq 0 ]]; then packages+=(nginx openssl); fi
    priv apt-get update
    priv apt-get install -y --no-install-recommends "${packages[@]}"
else
    log "1/11" "Skipping system packages (existing installation or NABS_SKIP_PACKAGES=1)"
fi

# ------------------------------------------------------- 2. the service user (no root)
log "2/11" "Service user '$SERVICE_USER'..."
if id -u "$SERVICE_USER" > /dev/null 2>&1; then
    echo "    exists"
else
    priv useradd --system --user-group --no-create-home --home-dir "$APP_DIR" \
        --shell /usr/sbin/nologin "$SERVICE_USER"
fi

# ------------------------------------------------------- 3. Python environment
if [[ "${NABS_SKIP_VENV:-0}" != 1 ]]; then
    log "3/11" "Python virtual environment and packages..."
    # A checkout made under umask 077 can hide new files from the service.
    if ! as_service_user test -r "$APP_DIR/nabs.py" || ! as_service_user test -r "$APP_DIR/web_server.py"; then
        priv chgrp "$SERVICE_GROUP" "$APP_DIR"
        priv chmod g+rx "$APP_DIR"
        priv find app scripts -type d -exec chgrp "$SERVICE_GROUP" {} + -exec chmod g+rx {} +
        priv find app scripts -type f -exec chgrp "$SERVICE_GROUP" {} + -exec chmod g+r {} +
        for source in ./*.py; do
            [[ "$source" != ./config.py && -f "$source" && ! -L "$source" ]] || continue
            priv chgrp "$SERVICE_GROUP" "$source"
            priv chmod g+r "$source"
        done
        as_service_user test -r "$APP_DIR/nabs.py" && as_service_user test -r "$APP_DIR/web_server.py" ||
            die "$SERVICE_USER cannot read NABS. Check the permissions of every parent directory of $APP_DIR."
    fi
    if [[ $updating -eq 1 ]]; then
        # 2.11 -> 2.12 adds only Waitress. Avoid resolving the full tree on an offline server.
        if ! venv/bin/python -c 'from waitress import create_server' 2>/dev/null; then
            requirement=$(grep -E '^waitress==[0-9.]+' requirements.txt)
            venv/bin/python -m pip --disable-pip-version-check install --no-deps "$requirement" ||
                die "Waitress is missing. Supply its wheel with PIP_FIND_LINKS and rerun the installer."
        fi
    else
        [[ -x venv/bin/python ]] || python3 -m venv venv
        venv/bin/python -m pip --disable-pip-version-check install -r requirements.txt ||
            die "Python dependencies failed. Check access to PyPI and GitHub or configure a local pip mirror. The database and NABS units have not been changed."
    fi
    # Waitress may already be installed by root with umask 077.
    if ! as_service_user ./venv/bin/python -c 'from waitress import create_server' 2>/dev/null; then
        site=$(venv/bin/python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
        if [[ "$site" == "$APP_DIR"/venv/* && -d "$site/waitress" && ! -L "$site/waitress" ]]; then
            priv find "$site/waitress" -type d -exec chgrp "$SERVICE_GROUP" {} + -exec chmod g+rx {} +
            priv find "$site/waitress" -type f -exec chgrp "$SERVICE_GROUP" {} + -exec chmod g+r {} +
        fi
        as_service_user ./venv/bin/python -c 'from waitress import create_server' ||
            die "$SERVICE_USER cannot import Waitress. Check access to venv and its site-packages."
    fi
else
    log "3/11" "Skipping the virtual environment (NABS_SKIP_VENV=1)"
fi
if [[ -n "${NABS_PYTHON:-}" ]]; then PYTHON="$NABS_PYTHON"
elif [[ -x venv/bin/python ]]; then PYTHON="$APP_DIR/venv/bin/python"
else PYTHON=python3; fi
FLASK="${NABS_FLASK:-$APP_DIR/venv/bin/flask}"

if [[ -n "${NABS_PSQL:-}" ]]; then PSQL_COMMAND="$NABS_PSQL"
elif [[ $EUID -eq 0 ]]; then PSQL_COMMAND="runuser -u postgres -- psql"
else PSQL_COMMAND="sudo -u postgres psql"; fi

if [[ -n "${NABS_HELPER:-}" ]]; then
    # shellcheck disable=SC2206
    HELPER=($NABS_HELPER)
else
    HELPER=("$PYTHON" "$APP_DIR/scripts/nabs_setup.py" --app-dir "$APP_DIR"
        --service-user "$SERVICE_USER" --service-group "$SERVICE_GROUP" --psql "$PSQL_COMMAND")
fi
helper() { "${HELPER[@]}" "$@"; }

# ------------------------------------------------------- 4. configuration (config.py)
log "4/11" "Configuration (config.py)..."
set +e
helper init-config
init_status=$?
set -e
case $init_status in
    0) echo "    A new config.py was created. BACK IT UP: it holds CREDENTIALS_ENCRYPTION_KEY - without that key the saved SSH passwords cannot be read." ;;
    3) echo "    The existing config.py is kept unchanged (secrets and DB settings are not touched)." ;;
    *) die "Could not prepare config.py" ;;
esac
helper check-config || die "Fix config.py (see above) and run the installer again. Do NOT generate a new CREDENTIALS_ENCRYPTION_KEY if passwords are already saved: put the original one back."

# ------------------------------------------------------- 5. PostgreSQL
log "5/11" "PostgreSQL database and user (names and password come from config.py)..."
if [[ $updating -eq 0 && "${NABS_SKIP_PACKAGES:-0}" != 1 ]]; then
    db_host=$(helper config-get DBHost)
    case "$db_host" in
        localhost|127.0.0.1|::1|"") priv systemctl start postgresql ;;
    esac
fi
helper provision-db || die "Could not create the database or the user"

# ------------------------------------------------------- 6. directories and rights
log "6/11" "Directories and access rights (no chmod 777)..."
mkdir -p logs backups user_uploads certs
priv chgrp "$SERVICE_GROUP" config.py
priv chmod 640 config.py
priv chown -R "$SERVICE_USER:$SERVICE_GROUP" logs backups user_uploads
priv chmod 750 logs backups user_uploads
# Persistent lock files can remain from an earlier root/manual run. Preserve
# their inodes so an active process cannot acquire a different lock for the same device.
priv mkdir -p logs/backup-locks
priv chown -R "$SERVICE_USER:$SERVICE_GROUP" logs/backup-locks
priv find logs/backup-locks -type d -exec chmod 750 {} +
priv find logs/backup-locks -type f -name '*.lock' -exec chmod 640 {} +
chmod 750 certs

# ------------------------------------------------------- 7. certificate
if [[ $SKIP_NGINX -eq 0 ]]; then
    if [[ ! -f "$CERT_FILE" && $SELF_SIGNED -eq 1 ]]; then
        log "7/11" "Creating a SELF-SIGNED certificate (test mode, --self-signed)..."
        openssl req -new -newkey rsa:4096 -days 365 -nodes -x509 \
            -keyout "$KEY_FILE" -out "$CERT_FILE" \
            -subj "/C=RU/ST=RU/L=City/O=NABS/OU=IT/CN=localhost"
    else
        log "7/11" "Using the existing certificate $CERT_FILE"
    fi
    chmod 600 "$KEY_FILE"
    chmod 644 "$CERT_FILE"
else
    log "7/11" "Skipping the certificate (--skip-nginx)"
fi

# ------------------------------------------------------- 8. can the service user work?
log "8/11" "Checking the rights of '$SERVICE_USER'..."
as_service_user test -r "$APP_DIR/config.py" ||
    die "$SERVICE_USER cannot read $APP_DIR/config.py (the directory must be traversable: check the rights of every parent directory, e.g. a home directory is usually closed)"
as_service_user test -w "$APP_DIR/logs" || die "$SERVICE_USER cannot write to $APP_DIR/logs"
as_service_user test -w "$APP_DIR/logs/backup-locks" ||
    die "$SERVICE_USER cannot write to $APP_DIR/logs/backup-locks"
as_service_user test -r "$APP_DIR/nabs.py" ||
    die "$SERVICE_USER cannot read the application files in $APP_DIR"

# ------------------------------------------------------- 9. database schema
log "9/11" "Database connection and schema..."
helper db-check || die "The database is not usable with the settings of config.py"
export FLASK_APP=app
# Only the running web process should bootstrap the administrator.
export NABS_COMPONENT=setup
# Widens credentials_password to TEXT on an existing database (idempotent, never touches
# the stored values). On a new database the table does not exist yet: nothing to do.
if [[ -n "${NABS_MIGRATE_TEXT_CMD:-}" ]]; then
    # shellcheck disable=SC2086
    $NABS_MIGRATE_TEXT_CMD
else
    "$PYTHON" scripts/migrate_credentials_password_text.py --apply
fi
if [[ -d migrations ]]; then
    "$FLASK" db upgrade                       # apply existing revisions only
else
    "$FLASK" db init
    "$FLASK" db migrate -m "Initial migration"
    "$FLASK" db upgrade
fi
if [[ -n "${NABS_RESTORE_SCHEMA_CMD:-}" ]]; then
    # shellcheck disable=SC2086
    $NABS_RESTORE_SCHEMA_CMD
else
    "$PYTHON" scripts/prepare_restore_schema.py --all
fi

unset NABS_COMPONENT
# The Flask CLI imports app as the installer user, which can leave root-owned log files.
priv find logs -maxdepth 1 -type f -name '*.log' -exec chown "$SERVICE_USER:$SERVICE_GROUP" {} +
if [[ "${NABS_SKIP_VENV:-0}" != 1 ]]; then
    as_service_user env NABS_COMPONENT=setup ./venv/bin/python -B -c 'import web_server, scheduler_runner, restore_worker' ||
        die "$SERVICE_USER could not load the web, scheduler or restore process. Check file permissions and dependencies."
fi

# ------------------------------------------------------- 10. services
log "10/11" "systemd service..."
target="$SYSTEMD_DIR/nabs.service"
rendered="$(mktemp)"
trap 'rm -f "$rendered"' EXIT
helper render "$APP_DIR/supervisor/nabs.service" > "$rendered"
backup="$SYSTEMD_DIR/nabs-backup-$(date +%Y%m%d%H%M%S)-$$"
priv mkdir -m 700 "$backup"
echo "    previous systemd files: $backup"
files=(nabs.service "${legacy[@]}" nabs.service.d/50-nabs-target.conf
       nabs-scheduler.service.d/50-nabs-target.conf nabs-restore-worker.service.d/50-nabs-target.conf)
for file in "${files[@]}"; do
    path="$SYSTEMD_DIR/$file"
    if [[ -f "$path" || -L "$path" ]]; then
        priv cp -a "$path" "$backup/${file//\//_}"
    fi
done
for unit in "${legacy[@]}"; do
    if [[ -f "$SYSTEMD_DIR/$unit" || -L "$SYSTEMD_DIR/$unit" ]]; then
        if [[ -L "$SYSTEMD_DIR/$unit" && ! -e "$SYSTEMD_DIR/$unit" ]]; then
            # git may have removed a template linked by a manual installation.
            priv rm -f "$SYSTEMD_DIR/multi-user.target.wants/$unit"
        else
            priv systemctl disable "$unit"
        fi
    fi
done
for file in "${files[@]}"; do
    priv rm -f "$SYSTEMD_DIR/$file"
done
priv install -m 644 "$rendered" "$target"
rm -f "$rendered"
trap - EXIT
if ! priv systemctl daemon-reload ||
   ! priv systemctl enable nabs.service ||
   ! priv systemctl start nabs.service ||
   ! priv systemctl is-active --quiet nabs.service; then
    priv journalctl -u nabs.service -n 30 --no-pager || true
    priv systemctl stop nabs.service || die "Check the failed unit before rollback. Backups: $backup"
    priv systemctl disable nabs.service || true
    for file in "${files[@]}"; do
        saved="$backup/${file//\//_}"
        if priv test -e "$saved" || priv test -L "$saved"; then
            priv cp -aT "$saved" "$SYSTEMD_DIR/$file"
        elif [[ "$file" == nabs.service ]]; then
            priv rm -f "$target"
        fi
    done
    priv systemctl daemon-reload
    die "nabs.service did not start. Unit files restored. Follow docs/DEPLOYMENT.md rollback before starting the previous version."
fi

# ------------------------------------------------------- 11. nginx
if [[ $SKIP_NGINX -eq 0 ]]; then
    log "11/11" "nginx..."
    site="$NGINX_DIR/sites-available/nabs"
    enabled="$NGINX_DIR/sites-enabled/nabs"
    created_site=0
    if [[ -f "$site" ]]; then
        echo "    $site exists: kept as it is"
    else
        rendered="$(mktemp)"
        helper render "$APP_DIR/supervisor/nabs" > "$rendered"
        priv install -m 644 "$rendered" "$site"
        rm -f "$rendered"
        priv rm -f "$NGINX_DIR/sites-enabled/default"
        created_site=1
    fi
    priv ln -sf "$site" "$enabled"
    if ! priv nginx -t; then
        if [[ $created_site -eq 1 ]]; then priv rm -f "$enabled"; fi
        die "nginx -t failed: nginx was NOT reloaded"
    fi
    nginx_action=start
    if priv systemctl is-active --quiet nginx; then nginx_action=reload; fi
    if ! priv systemctl "$nginx_action" nginx; then
        priv journalctl -u nginx.service -b -n 25 --no-pager || true
        if command -v ss >/dev/null; then
            priv ss -ltnp 'sport = :80 or sport = :443' || true
        fi
        die "nginx $nginx_action failed. Check ports 80/443 and nginx logs. Use --skip-nginx for an existing proxy."
    fi

else
    log "11/11" "Skipping nginx (--skip-nginx)"
fi

echo ""
echo "=== NABS is installed: https://localhost (the application listens on 127.0.0.1:8000) ==="
if [[ $SELF_SIGNED -eq 1 ]]; then echo "The certificate is self-signed: confirm it in the browser."; fi
echo ""
echo "First installation only - the default admin (admin@admin.local) was created on the first start;"
echo "its random password was written ONCE to the service log:"
echo "  journalctl -u nabs --since \"5 minutes ago\" | grep -A 5 'Default admin user created'"
echo "Log in and change it. More users: python3 create_user.py -a <email>"
echo ""
echo "Keep a copy of config.py (CREDENTIALS_ENCRYPTION_KEY) in a safe place."
