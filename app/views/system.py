import threading
from concurrent.futures import Future
from flask import jsonify, session
from app import app
from app.modules.auth.auth_users_ldap import check_auth
from app.modules.bulk_backup import run_backup


@app.route("/api/run_backup_now", methods=["POST"])
@check_auth
def run_backup_now():
    if session.get("rights") != "sadmin":
        return jsonify({"error": "Permission denied"}), 403
    started = Future()
    threading.Thread(
        target=run_backup, args=(started,), daemon=False, name="manual-bulk-backup"
    ).start()
    try:
        if not started.result():
            return jsonify(status="running", error="Backup already running."), 409
    except OSError:
        return jsonify(error="Cannot acquire the bulk backup lock."), 503
    return jsonify(status="started"), 202
