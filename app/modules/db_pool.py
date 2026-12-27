"""PostgreSQL pools for the web, scheduler and restore processes."""

from typing import Mapping, Optional
from urllib.parse import quote

# ---- per-process pool of the web workers and of the scheduler's Flask-SQLAlchemy engine
DEFAULT_POOL_SIZE = 2
DEFAULT_MAX_OVERFLOW = 4
DEFAULT_POOL_TIMEOUT = 60  # seconds to wait for a free connection before an error
DEFAULT_POOL_RECYCLE = 3600  # seconds; a connection older than this is replaced

# ---- the APScheduler job store has a pool of its own (separate engine)
JOBSTORE_POOL_SIZE = 1
JOBSTORE_MAX_OVERFLOW = 2

# ---- PostgreSQL
DEFAULT_MAX_CONNECTIONS = 100
DEFAULT_SUPERUSER_RESERVED = 3
ADMIN_RESERVE = 2  # connections kept for flask db, scripts and a psql session
NORNIR_WORKERS = 20  # num_workers of the threaded Nornir runner (helpers.py)
WARN_RATIO = 0.8  # of the connections that are really available for NABS

OPTION_LIMITS = {
    "pool_size": (1, 50),
    "max_overflow": (0, 50),
    "pool_timeout": (1, 300),
    "pool_recycle": (60, 86400),
}


def _integer_in_range(value, low: int, high: int, default: int) -> int:
    """value if it is a real integer in [low, high], otherwise the default."""
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return value if low <= value <= high else default


def engine_options(values: Optional[Mapping] = None) -> dict:
    """
    SQLAlchemy engine options for the web workers / the scheduler. `values` holds the
    optional DB_POOL_* settings of config.py; a missing, wrong or absurd value falls
    back to the default (the application must start with an old config.py).
    """
    values = values or {}
    return {
        "pool_size": _integer_in_range(
            values.get("DB_POOL_SIZE"), *OPTION_LIMITS["pool_size"], DEFAULT_POOL_SIZE
        ),
        "max_overflow": _integer_in_range(
            values.get("DB_MAX_OVERFLOW"),
            *OPTION_LIMITS["max_overflow"],
            DEFAULT_MAX_OVERFLOW,
        ),
        "pool_timeout": _integer_in_range(
            values.get("DB_POOL_TIMEOUT"),
            *OPTION_LIMITS["pool_timeout"],
            DEFAULT_POOL_TIMEOUT,
        ),
        "pool_recycle": _integer_in_range(
            values.get("DB_POOL_RECYCLE"),
            *OPTION_LIMITS["pool_recycle"],
            DEFAULT_POOL_RECYCLE,
        ),
        # a connection that PostgreSQL closed (restart, idle timeout, failover) is
        # detected before use and replaced instead of failing the request
        "pool_pre_ping": True,
    }


def jobstore_engine_options() -> dict:
    """The job store only reads / writes a few rows: a tiny pool is enough."""
    return {
        "pool_size": JOBSTORE_POOL_SIZE,
        "max_overflow": JOBSTORE_MAX_OVERFLOW,
        "pool_timeout": DEFAULT_POOL_TIMEOUT,
        "pool_recycle": DEFAULT_POOL_RECYCLE,
        "pool_pre_ping": True,
    }


def peak_per_process(options: Mapping) -> int:
    """The most connections one process can hold open."""
    return int(options["pool_size"]) + int(options["max_overflow"])


def estimate_connections(
    workers: int,
    options: Mapping,
    scheduler_processes: int = 1,
    jobstore_options: Optional[Mapping] = None,
    admin_reserve: int = ADMIN_RESERVE,
) -> dict:
    """The worst case (every pool full at the same moment) split into its parts."""
    jobstore = jobstore_options or jobstore_engine_options()
    web = workers * peak_per_process(options)
    scheduler = scheduler_processes * (
        peak_per_process(options) + peak_per_process(jobstore)
    )
    restore = peak_per_process(options)
    return {
        "restore": restore,
        "web": web,
        "scheduler": scheduler,
        "admin": admin_reserve,
        "total": web + scheduler + restore + admin_reserve,
        "per_process": peak_per_process(options),
        "workers": workers,
    }


def available_for_nabs(
    max_connections: int, reserved: int, used_by_others: int = 0
) -> int:
    """Connections NABS may use: the limit minus the superuser reserve and other clients."""
    return max(0, max_connections - reserved - used_by_others)


def assess(estimate_total: int, available: int) -> tuple:
    """('ok' | 'warning' | 'error', message)."""
    if available <= 0:
        return "error", "PostgreSQL has no connections left for NABS"
    if estimate_total > available:
        return (
            "error",
            f"worst case {estimate_total} connections > {available} available: under load "
            "PostgreSQL would refuse connections (too many clients). Lower the number of "
            "workers or DB_POOL_SIZE / DB_MAX_OVERFLOW, or raise max_connections "
            "after checking the memory of the server.",
        )
    if estimate_total > available * WARN_RATIO:
        return (
            "warning",
            f"worst case {estimate_total} of {available} available connections "
            f"(more than {int(WARN_RATIO * 100)}%): little room left for other applications",
        )
    return "ok", f"worst case {estimate_total} of {available} available connections"


def database_url(user, password, host, port, name) -> str:
    """
    postgresql://user:password@host:port/name with every part percent-encoded: a password
    with @ / : % # ? or a space would otherwise break the URL (SQLAlchemy decodes it).
    """
    host = str(host)
    if ":" in host and not host.startswith("["):  # an IPv6 address
        host = f"[{host}]"
    return (
        f"postgresql://{quote(str(user), safe='')}:{quote(str(password), safe='')}"
        f"@{host}:{port}/{quote(str(name), safe='')}"
    )
