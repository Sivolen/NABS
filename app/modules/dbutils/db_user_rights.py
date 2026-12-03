from app.models import Users
from app import logger

from flask import session, redirect, url_for, flash

from app.modules.dbutils.db_users_permission import check_allowed_device
from app.modules.access import can_access_device, parse_id


def check_user_rights(user_email: str) -> str:
    """
    This function is needed to check user rights
    Parm:
        user_email: str
    return:
        str
    """
    user_right = (
        Users.query.with_entities(Users.role).filter_by(email=user_email).first()
    )
    return user_right[0] if user_right is not None else "user"


# Decorator for check authorizations users
def check_user_role_redirect(function):
    def wrapper_function(*args, **kwargs):
        if (
            "rights" not in session
            or session["rights"] == ""
            or not session["rights"] == "sadmin"
        ):
            logger.info(
                "Access check for %s (user_id=%s)",
                function.__name__,
                session.get("user_id"),
            )
            return redirect(url_for("devices"))
        else:
            logger.info(
                "Access check for %s (user_id=%s)",
                function.__name__,
                session.get("user_id"),
            )
            return function(*args, **kwargs)

    wrapper_function.__name__ = function.__name__
    return wrapper_function


# Decorator for checking user authorization and blocking if the user does not have enough rights
def check_user_role_block(function):
    def wrapper_function(*args, **kwargs):
        if (
            "rights" not in session
            or session["rights"] == ""
            or not session["rights"] in ["sadmin", "admin", "user"]
        ):
            logger.info(
                "Access denied to %s (user_id=%s)",
                function.__name__,
                session.get("user_id"),
            )
            return "Access denied", 403
        else:
            logger.info(
                "Access granted to %s (user_id=%s)",
                function.__name__,
                session.get("user_id"),
            )
            return function(*args, **kwargs)

    wrapper_function.__name__ = function.__name__
    return wrapper_function


# Decorator restricting access to 'sadmin' and 'admin' roles only (blocks 'user').
# Use this for management surfaces that are not scoped per-device-group, such as
# credentials management, where a plain 'user' role must not get access at all.
def check_admin_or_above_block(function):
    def wrapper_function(*args, **kwargs):
        if "rights" not in session or session["rights"] not in ["sadmin", "admin"]:
            logger.info(
                "Admin access required for %s (user_id=%s)",
                function.__name__,
                session.get("user_id"),
            )
            return "Access denied", 403
        logger.info(
            "Access granted to %s (user_id=%s)",
            function.__name__,
            session.get("user_id"),
        )
        return function(*args, **kwargs)

    wrapper_function.__name__ = function.__name__
    return wrapper_function


def is_group_allowed_for_user(group_id, session_obj) -> bool:
    """
    Returns True if the given user_group_id is one the current session's user
    is allowed to operate on. 'sadmin' bypasses the check (full access).
    Used to scope credentials / associations to the caller's own groups, so a
    non-sadmin user can't read or modify data belonging to a group they are
    not a member of (see check_allowed_device for the equivalent for devices).
    """
    if session_obj.get("rights") == "sadmin":
        return True
    allowed_groups = session_obj.get("allowed_devices") or []
    try:
        return int(group_id) in [int(g) for g in allowed_groups]
    except (TypeError, ValueError):
        return False


def check_user_permission(function):
    """
    The user must be allowed to use the device from the URL (device_id): sadmin may
    use every device, others only the devices of their user groups. A device_id that
    is not a valid number, or a session without the groups, is a refusal, not a 500.
    """

    def wrapper_function(*args, **kwargs):
        device_id = parse_id(kwargs.get("device_id"))
        if device_id is not None and session.get("rights") == "sadmin":
            return function(*args, **kwargs)
        if device_id is None or not can_access_device(session, device_id):
            logger.info(
                "Access check for %s (user_id=%s)",
                function.__name__,
                session.get("user_id"),
            )
            flash("View config for this device is not allowed", "warning")
            return redirect(url_for("devices"))
        logger.info(
            "Access check for %s (user_id=%s)",
            function.__name__,
            session.get("user_id"),
        )
        return function(*args, **kwargs)

    wrapper_function.__name__ = function.__name__
    return wrapper_function
