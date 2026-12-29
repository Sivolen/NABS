#!venv/bin/python3
"""Command-line entry point for bulk configuration backup."""

from app import logger
from app.modules.backup_service import backup_config_on_db as backup_config_on_db
from app.modules.bulk_backup import run_backup as run_backup

__all__ = ["run_backup", "backup_config_on_db", "main"]


def main() -> None:
    logger.info("Starting backup process")
    run_backup()
    logger.info("Backup process completed")


if __name__ == "__main__":
    main()
