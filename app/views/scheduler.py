"""
Views for scheduler configuration and status API.
"""

import logging
from datetime import datetime, timezone
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from config import SCHEDULER_TIMEZONE
from zoneinfo import ZoneInfo

from flask import (
    render_template,
    request,
    flash,
    redirect,
    url_for,
    session,
    abort,
)

from app import app
from app.modules.auth.auth_users_ldap import check_auth
from app.modules.dbutils.db_user_rights import check_user_role_redirect
from app.modules.scheduler_manager import (
    get_scheduler_status,
    update_scheduler_job,
    get_scheduler_full_status,
)
from app.modules.dbutils.db_scheduler import (
    update_scheduler_settings,
    init_default_scheduler_settings,
    get_scheduler_next_run_time_from_db,
    get_last_backup_run,
)

logger = logging.getLogger(__name__)


@app.route("/scheduler/", methods=["GET", "POST"])
@check_auth
@check_user_role_redirect
def scheduler_settings():
    """
    Scheduler configuration page.
    Only accessible by sadmin.
    """
    if session.get("rights") != "sadmin":
        logger.warning(
            f"User {session.get('user')} attempted to access scheduler without sadmin rights"
        )
        abort(403)

    # Ensure default settings exist in DB
    init_default_scheduler_settings()

    if request.method == "POST":
        is_enabled = "is_enabled" in request.form
        trigger_type = request.form.get("trigger_type", "interval")
        try:
            interval_seconds = int(request.form.get("interval_seconds") or 3600)
            cron_expression = request.form.get("cron_expression", "0 2 * * *").strip()
            if trigger_type not in {"interval", "cron"}:
                raise ValueError("Unknown trigger type")
            if trigger_type == "cron":
                CronTrigger.from_crontab(cron_expression, timezone=SCHEDULER_TIMEZONE)
            if interval_seconds < 60 or interval_seconds > 2147483647:
                raise ValueError("Invalid interval")
        except (ValueError, OverflowError):
            flash(
                "Enter a valid schedule (interval of at least 60 seconds or a valid cron expression).",
                "warning",
            )
            return redirect(url_for("scheduler_settings"))

        success = update_scheduler_settings(
            is_enabled, trigger_type, interval_seconds, cron_expression
        )
        if success:
            update_scheduler_job()  # Notifies the scheduler (no-op in standalone)
            flash(
                "Scheduler settings updated. Changes will take effect within a minute.",
                "success",
            )
            logger.info(
                f"Scheduler settings updated by {session.get('user')}: enabled={is_enabled}, type={trigger_type}"
            )
        else:
            flash("Failed to update scheduler settings.", "danger")
            logger.error(
                f"Failed to update scheduler settings by {session.get('user')}"
            )
        return redirect(url_for("scheduler_settings"))

    status = get_scheduler_status()
    next_runs = []
    next_run = (
        get_scheduler_next_run_time_from_db()
        if status["is_enabled"] and status["scheduler_running"]
        else None
    )
    if next_run:
        try:
            trigger = (
                CronTrigger.from_crontab(
                    status["cron_expression"], timezone=SCHEDULER_TIMEZONE
                )
                if status["trigger_type"] == "cron"
                else IntervalTrigger(
                    seconds=status["interval_seconds"], timezone=SCHEDULER_TIMEZONE
                )
            )
            previous = (
                next_run.replace(tzinfo=timezone.utc)
                if next_run.tzinfo is None
                else next_run
            )
            now = datetime.now(timezone.utc)
            if previous >= now:
                next_runs.append(
                    previous.astimezone(trigger.timezone).strftime("%Y-%m-%d %H:%M:%S")
                )
                for _ in range(2):
                    previous = trigger.get_next_fire_time(previous, previous)
                    if previous is None:
                        break
                    next_runs.append(
                        previous.astimezone(trigger.timezone).strftime(
                            "%Y-%m-%d %H:%M:%S"
                        )
                    )
        except (ValueError, OverflowError):
            logger.warning("Cannot preview invalid scheduler settings")
    last_run = get_last_backup_run()
    if last_run:
        for key in ("started_at", "finished_at"):
            stamp = last_run[key]
            if stamp:
                last_run[key] = (
                    stamp.replace(tzinfo=timezone.utc)
                    .astimezone(ZoneInfo(SCHEDULER_TIMEZONE))
                    .strftime("%Y-%m-%d %H:%M:%S")
                )
    return render_template(
        "scheduler.html",
        settings=status,
        next_runs=next_runs,
        last_run=last_run,
        scheduler_timezone=SCHEDULER_TIMEZONE,
        settings_menu_active=True,
        scheduler_menu_active=True,
    )


@app.route("/api/scheduler_status")
@check_auth
def api_scheduler_status():
    """
    API endpoint returning full scheduler status (enabled, running, active).
    Used by the sidebar status indicator.
    """
    return get_scheduler_full_status()
