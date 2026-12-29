from sqlalchemy import text
from app import db, logger


def search_in_db(request_data: str, user_id: int) -> list | None:
    """
    Поиск по конфигам с учётом прав пользователя.
    Возвращает список результатов (каждая запись – словарь).
    """
    if not isinstance(request_data, str) or not request_data:
        logger.info("Search request is empty")
        return []
    if not isinstance(user_id, int) or user_id is None:
        logger.info("Invalid user ID")
        return []

    try:
        sql = text(
            """
            WITH matches AS (
                SELECT configs.id, configs.device_ip, configs.device_id,
                       configs.timestamp, devices.device_hostname, device_config,
                       greatest(strpos(lower(device_config), lower(:search)) - 120, 1) AS start_at,
                       greatest(250, char_length(:search) + 240) AS snippet_length
                FROM configs
                LEFT JOIN devices ON devices.id = configs.device_id
                WHERE strpos(lower(device_config), lower(:search)) > 0
                  AND EXISTS (
                      SELECT 1 FROM associating_device
                      JOIN group_permission ON group_permission.user_group_id = associating_device.user_group_id
                      WHERE associating_device.device_id = configs.device_id
                        AND group_permission.user_id = :user_id
                  )
                ORDER BY configs.timestamp DESC, configs.id DESC
                LIMIT 100
            )
            SELECT id, device_ip, device_id, device_hostname, timestamp,
                   (CASE WHEN start_at > 1 THEN '…' ELSE '' END)
                   || substring(device_config, start_at, snippet_length)
                   || (CASE WHEN start_at + snippet_length <= char_length(device_config)
                            THEN '…' ELSE '' END) AS config_snippet
            FROM matches
            ORDER BY timestamp DESC, id DESC
        """
        )
        rows = db.session.execute(
            sql, {"search": request_data, "user_id": user_id}
        ).fetchall()

        results = []
        for idx, row in enumerate(rows, start=1):
            snippet = row.config_snippet or ""
            snippet_lines = snippet.splitlines()
            results.append(
                {
                    "html_element_id": idx,
                    "config_id": row.id,
                    "device_id": row.device_id,
                    "device_ip": row.device_ip,
                    "device_hostname": row.device_hostname,
                    "timestamp": row.timestamp,
                    "config_snippet": snippet_lines,
                }
            )
        return results

    except Exception as error:
        logger.error("Configuration search failed (%s)", type(error).__name__)
        return None
