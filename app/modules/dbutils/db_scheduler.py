# app/modules/dbutils/db_scheduler.py
from datetime import datetime, timezone
from app.models import SchedulerSettings, db, SchedulerHeartbeat, BackupRun
from app import logger


def get_scheduler_settings() -> SchedulerSettings | None:
    """Возвращает настройки планировщика или None."""
    try:
        return SchedulerSettings.query.first()
    except Exception as e:
        logger.error(f"Failed to get scheduler settings: {e}")
        return None


def update_scheduler_settings(
    is_enabled, trigger_type, interval_seconds, cron_expression
) -> bool:
    """Обновляет или создаёт настройки планировщика."""
    try:
        settings = SchedulerSettings.query.first()
        if not settings:
            settings = SchedulerSettings()
            db.session.add(settings)
        settings.is_enabled = is_enabled
        settings.trigger_type = trigger_type
        settings.interval_seconds = interval_seconds
        settings.cron_expression = cron_expression
        db.session.commit()
        return True
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to update scheduler settings: {e}")
        return False


def init_default_scheduler_settings() -> None:
    """Создаёт запись с настройками по умолчанию, если её нет."""
    try:
        if not SchedulerSettings.query.first():
            default = SchedulerSettings()
            db.session.add(default)
            db.session.commit()
            logger.info("Default scheduler settings created.")
    except Exception as e:
        logger.error(f"Failed to init default scheduler settings: {e}")


def update_scheduler_heartbeat(
    status: str = "running", next_run_time: datetime = None
) -> bool:
    try:
        heartbeat = SchedulerHeartbeat.query.first()
        if not heartbeat:
            heartbeat = SchedulerHeartbeat()
            db.session.add(heartbeat)
        heartbeat.last_seen = datetime.now(timezone.utc)
        heartbeat.status = status
        heartbeat.next_run_time = (
            next_run_time.astimezone(timezone.utc).replace(tzinfo=None)
            if next_run_time is not None and next_run_time.tzinfo is not None
            else next_run_time
        )
        db.session.commit()
        return True
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to update scheduler heartbeat: {e}")
        return False


def get_scheduler_heartbeat() -> dict | None:
    try:
        heartbeat = SchedulerHeartbeat.query.first()
        if not heartbeat:
            return None
        return {"last_seen": heartbeat.last_seen, "status": heartbeat.status}
    except Exception as e:
        logger.error(f"Failed to get scheduler heartbeat: {e}")
        return None


def get_scheduler_next_run_time_from_db() -> datetime | None:
    """Возвращает next_run_time из таблицы scheduler_heartbeat."""
    try:
        heartbeat = SchedulerHeartbeat.query.first()
        return heartbeat.next_run_time if heartbeat else None
    except Exception as e:
        logger.error(f"Failed to get next_run_time from DB: {e}")
        return None


def begin_backup_run() -> int | None:
    try:
        run = BackupRun()
        db.session.add(run)
        db.session.flush()
        run_id = run.id
        db.session.commit()
        return run_id
    except Exception:
        db.session.rollback()
        logger.exception("Could not record bulk backup start")
        return None


def finish_backup_run(run_id, status, total, failed) -> None:
    if run_id is None:
        return
    try:
        run = db.session.get(BackupRun, run_id)
        if run is None:
            return
        run.finished_at = datetime.now(timezone.utc).replace(tzinfo=None)
        run.status = status
        run.total = total
        run.failed = failed
        db.session.commit()
    except Exception:
        db.session.rollback()
        logger.exception("Could not record bulk backup result")


def get_last_backup_run() -> dict | None:
    try:
        run = BackupRun.query.order_by(BackupRun.id.desc()).first()
        if run is None:
            return None
        return {
            "started_at": run.started_at,
            "finished_at": run.finished_at,
            "status": run.status,
            "total": run.total,
            "failed": run.failed,
        }
    except Exception:
        db.session.rollback()
        logger.exception("Could not read bulk backup history")
        return None
