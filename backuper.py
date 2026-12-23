#!venv/bin/python3
"""Bulk backup entry point used by the CLI, scheduler and manual batch action."""

from typing import List, Dict, Any

from nornir.core.exceptions import NornirExecutionError
from nornir.core.task import AggregatedResult
from nornir_utils.plugins.functions import print_result

from app import app, logger
from app.modules.backup_service import backup_config_on_db, backup_task_data
from app.modules.dbutils.db_users import get_notification_recipients
from app.modules.dbutils.db_scheduler import begin_backup_run, finish_backup_run
from app.modules.email_sender import send_backup_report_email
from app.modules.helpers import Helpers
from config import (
    conn_timeout,
    SMTP_HOST,
    SMTP_FROM,
    SMTP_PORT,
    SMTP_AUTH,
    SMTP_USER,
    SMTP_PASSWORD,
    NABS_BASE_URL,
)

drivers = Helpers(conn_timeout=conn_timeout)


def run_backup() -> None:
    """The main backup process: polling devices, collecting changes and errors, and sending a report."""
    with app.app_context():
        run_id = begin_backup_run()
    status = "failed"
    total = failed = None
    try:
        with drivers.nornir_driver_sql() as nr_driver:
            # Run backup on all devices
            result: AggregatedResult = nr_driver.run(
                name="Backup configurations",
                task=backup_config_on_db,
            )

            changed_devices: List[Dict[str, Any]] = []
            failed_devices: List[Dict[str, Any]] = []
            first_backups: List[Dict[str, Any]] = []
            skipped_devices: List[Dict[str, Any]] = []
            unchanged_devices = 0
            total_devices: int = 0

            # Analysis of the results of each device
            for hostname, task_result in result.items():
                total_devices += 1

                device_data = backup_task_data(task_result)
                host = task_result[0].host if task_result else None
                status = device_data.get("connection_status")
                device_name = (
                    (host.data.get("display_name") or host.name) if host else hostname
                )
                if device_data.get("skipped"):
                    skipped_devices.append(
                        {
                            "hostname": device_name,
                            "ip": host.hostname if host else None,
                            "reason": status,
                        }
                    )
                elif status and status != "Ok":
                    failed_devices.append(
                        {
                            "hostname": device_name,
                            "ip": host.hostname if host else None,
                            "error": status,
                        }
                    )
                elif device_data.get("first_backup"):
                    first_backups.append(device_data)
                elif device_data.get("changed"):
                    changed_devices.append(device_data)
                else:
                    unchanged_devices += 1

            logger.info(
                "Backup totals: %s devices, %s first backups, %s changed, %s unchanged, %s skipped, %s failed",
                total_devices,
                len(first_backups),
                len(changed_devices),
                unchanged_devices,
                len(skipped_devices),
                len(failed_devices),
            )
            total = total_devices
            failed = len(failed_devices)
            status = "errors" if failed else "completed"

            # Outputting results to the console (for debugging)
            print_result(result, vars=["stdout"])  # type: ignore

            # Sending an email report
            with app.app_context():
                recipient_emails: List[str] = get_notification_recipients()

            if recipient_emails and (changed_devices or failed_devices):
                send_backup_report_email(
                    total=total_devices,
                    changed=changed_devices,
                    failed=failed_devices,
                    recipients=recipient_emails,
                    smtp_host=SMTP_HOST,
                    smtp_from=SMTP_FROM,
                    smtp_port=SMTP_PORT,
                    smtp_auth=SMTP_AUTH,
                    smtp_user=SMTP_USER,
                    smtp_password=SMTP_PASSWORD,
                    base_url=NABS_BASE_URL,
                )
            else:
                if not recipient_emails:
                    logger.info(
                        "No users have subscribed to notifications. Email not sent."
                    )
                elif not changed_devices and not failed_devices:
                    logger.info("No changes or errors. The email is not sent.")

    except NornirExecutionError as e:
        status = "failed"
        logger.error(f"Backup process failed: {e}")
    except Exception as e:
        status = "failed"
        logger.error(f"Unexpected error: {e}")
    finally:
        with app.app_context():
            finish_backup_run(run_id, status, total, failed)


def main() -> None:
    logger.info("Starting backup process")
    run_backup()
    logger.info("Backup process completed")


if __name__ == "__main__":
    main()
