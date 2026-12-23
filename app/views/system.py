import threading
from flask import jsonify, session
from app import app
from app.modules.auth.auth_users_ldap import check_auth
from app.modules.bulk_backup import run_backup


@app.route("/api/run_backup_now", methods=["POST"])
@check_auth
def run_backup_now():
    if session.get("rights") != "sadmin":
        return jsonify({"error": "Permission denied"}), 403
    thread = threading.Thread(target=run_backup)
    thread.start()
    return jsonify({"status": "started"}), 202
