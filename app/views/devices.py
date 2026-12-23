import collections

from flask import (
    render_template,
    request,
    flash,
    session,
    url_for,
    redirect,
    jsonify,
)

from app.modules.access import can_access_device, has_admin_role, parse_id
from app.modules.dbutils.db_credentials import (
    get_allowed_credentials,
    get_credentials,
)
from app.modules.dbutils.db_user_rights import is_group_allowed_for_user
from app.modules.dbutils.db_drivers import get_all_drivers, get_driver_settings
from app.modules.crypto import decrypt
from app.modules.dbutils.db_utils import (
    delete_device,
    get_device_row_state,
    update_device,
)
from app.modules.dbutils.db_devices import (
    add_device,
    get_devices_by_rights,
    get_devices_env,
    get_device_id,
    update_driver_switch_status,
)
from app.modules.dbutils.db_groups import (
    get_all_devices_group,
)
from app.modules.dbutils.db_validation import (
    get_device_validation_status,
    get_all_validation_profiles,
)
from app.models import DeviceBackupJob, ValidationResult
from app.modules.backup_jobs import PENDING_STATES, job_deadline
from app.modules.dbutils.db_users_permission import (
    get_associate_user_group,
    create_associate_device_group,
    convert_user_group_in_association_id,
    get_association_user_and_device,
    delete_associate_by_list,
)
from app.modules.upload_config import process_uploaded_config
from app.utils import check_ip
from app import app, db, logger
from app.modules.auth.auth_users_ldap import check_auth

from config import drivers, CREDENTIALS_ENCRYPTION_KEY, conn_timeout


@app.route("/api/devices/test_connection", methods=["POST"])
@check_auth
def test_device_connection():
    """Authenticate using the form's connection settings, without saving a backup."""
    from napalm import get_network_driver
    from netmiko import ConnectHandler

    if not has_admin_role(session):
        return jsonify(error="Permission denied"), 403
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify(error="Invalid connection settings"), 400
    address = data.get("address")
    port = parse_id(data.get("port"))
    credentials_id = parse_id(data.get("credentials_id"))
    platform = data.get("platform")
    if (
        not isinstance(address, str)
        or not check_ip(address)
        or not port
        or port > 65535
        or not credentials_id
        or not isinstance(platform, str)
    ):
        return jsonify(error="Enter valid connection settings"), 400
    existing = get_device_id(ipaddress=address)
    if existing and not can_access_device(session, existing[0]):
        return jsonify(error="Permission denied"), 403
    credentials = get_credentials(credentials_id)
    if not credentials or not is_group_allowed_for_user(
        credentials["credentials_user_group"], session
    ):
        return jsonify(error="Permission denied"), 403
    custom = platform.startswith("custom_")
    if custom:
        profile_id = parse_id(platform.removeprefix("custom_"))
        profile = get_driver_settings(profile_id) if profile_id else None
        if not profile or not profile.get("drivers_platform"):
            return jsonify(error="Invalid custom driver"), 400
        platform = profile["drivers_platform"]
    elif platform not in {driver["driver"] for driver in drivers}:
        return jsonify(error="Invalid platform"), 400

    connection = None
    try:
        password = decrypt(
            credentials["credentials_password"], CREDENTIALS_ENCRYPTION_KEY
        )
        if password is None:
            return jsonify(error="Credentials could not be decrypted"), 400
        db.session.rollback()
        timeout = min(15, conn_timeout)
        if custom:
            connection = ConnectHandler(
                device_type=platform,
                host=address,
                port=port,
                username=credentials["credentials_username"],
                password=password,
                conn_timeout=timeout,
                auth_timeout=timeout,
                banner_timeout=timeout,
            )
        else:
            connection = get_network_driver(platform)(
                hostname=address,
                username=credentials["credentials_username"],
                password=password,
                timeout=timeout,
                optional_args={"port": port, "conn_timeout": timeout},
            )
            connection.open()
        return jsonify(status="ok")
    except Exception as error:
        logger.warning("Device connection test failed: %s", type(error).__name__)
        return jsonify(error=f"Connection failed ({type(error).__name__})"), 400
    finally:
        if connection is not None:
            try:
                if custom:
                    connection.disconnect()
                else:
                    connection.close()
            except Exception:
                logger.warning("Could not close device connection test")


def _refuse(action: str):
    """A refused request changes nothing: log it, tell the user, go back."""
    logger.warning(
        f"User: {session.get('user')} ({session.get('rights')}) was refused to {action}"
    )
    flash("You are not allowed to do this", "warning")
    return redirect(url_for("devices"))


def _credentials_allowed(credentials_id) -> bool:
    """The credentials profile must belong to a user group of the current user."""
    profile = get_credentials(credentials_id=credentials_id)
    return bool(profile) and is_group_allowed_for_user(
        profile["credentials_user_group"], session
    )


@check_auth
def devices():
    """
    This function render devices page
    """
    group_result: bool = True
    devices_menu_active = True
    logger.info(f"User: {session['user']} opens the devices page")

    # If there are post requests from the form, we start processing these requests [add, delete, change device].
    if request.method == "POST" and request.form.get("add_device_btn"):
        if not has_admin_role(session):
            return _refuse("add a device")
        user_groups: list = request.form.getlist("add_user_groups")
        credentials_id = parse_id(request.form.get("add_credentials_profile"))
        group_id = parse_id(request.form.get("device_group"))
        ssh_port = parse_id(request.form.get("add_port"))
        if credentials_id is None:
            flash(
                "Choose an available credentials profile before adding a device",
                "warning",
            )
            return redirect(url_for("devices"))
        if group_id is None or ssh_port is None or ssh_port > 65535:
            flash(
                "Choose a device group and enter an SSH port from 1 to 65535", "warning"
            )
            return redirect(url_for("devices"))
        page_data = {
            "group_id": group_id,
            "hostname": request.form.get("add_hostname"),
            "ipaddress": request.form.get("add_ipaddress"),
            "connection_driver": request.form.get("add_platform", ""),
            "ssh_port": ssh_port,
            "credentials_id": credentials_id,
            "is_enabled": True if request.form.get("add_is_enabled_switch") else False,
        }
        if not _credentials_allowed(page_data["credentials_id"]):
            return _refuse("use this credentials profile for a new device")
        logger.info(
            f"User: {session['user']} add a new device {page_data['ipaddress']}"
        )
        driver = page_data["connection_driver"] or ""
        page_data["custom_drivers_switch"] = driver.startswith("custom_")
        if page_data["custom_drivers_switch"]:
            profile_id = parse_id(driver.removeprefix("custom_"))
            if profile_id is None:
                flash("Choose a valid custom driver", "warning")
                return redirect(url_for("devices"))
            page_data["connection_driver"] = str(profile_id)
        if (
            not page_data["hostname"]
            or not page_data["ipaddress"]
            or not page_data["connection_driver"]
            or not page_data["ssh_port"]
        ):
            flash("All fields must be filled", "warning")
            return redirect(url_for("devices"))

        if get_device_id(ipaddress=page_data["ipaddress"]):
            logger.info(
                f"User: {session['user']} tried to add a device:"
                f" {page_data['ipaddress']} that is already in the database"
            )
            flash("The device is already in the database", "warning")
            return redirect(url_for("devices"))

        if not check_ip(page_data["ipaddress"]):
            logger.info(
                f"User: {session['user']} tried to add a device with the wrong ip"
                f" address {page_data['ipaddress']}"
            )
            flash("The IP address is incorrect", "warning")
            return redirect(url_for("devices"))
        result = add_device(**page_data)
        if not result:
            logger.info(
                f"Adding a new device {page_data['ipaddress']} by user"
                f" {session['user']} ended with an error"
            )
            flash(
                (
                    "There was an error when chiseling a new device"
                    f" {page_data['ipaddress']}"
                ),
                "danger",
            )
            return redirect(url_for("devices"))
        device_id = get_device_id(ipaddress=page_data["ipaddress"])[0]
        if result and user_groups != []:
            for group_id in user_groups:
                group_result = create_associate_device_group(
                    device_id=int(device_id),
                    user_group_id=int(group_id),
                )
                if not group_result:
                    flash(
                        "An error occurred while adding the user group",
                        "danger",
                    )
            return redirect(url_for("devices"))
        if result:
            logger.info(
                f"User: {session['user']} added a new device {page_data['ipaddress']}"
            )
            flash("The device has been added", "success")
            return redirect(url_for("devices"))
        #
    # Delete a new device
    if request.method == "POST" and request.form.get("del_device_btn"):
        device_id = parse_id(request.form.get("del_device_btn"))
        if (
            device_id is None
            or not has_admin_role(session)
            or not can_access_device(session, device_id)
        ):
            return _refuse(f"delete device {request.form.get('del_device_btn')!r}")
        logger.info(
            f"User: {session['user']} is trying to remove the device 10 {device_id}"
        )
        result: bool = delete_device(device_id=device_id)

        if not result:
            logger.info(f"Device {device_id} removed")
            flash(f"An error occurred when deleting a device {device_id}", "danger")
            return redirect(url_for("devices"))

        logger.info(f"Device {device_id} removed")
        flash("The device has been removed", "success")
        return redirect(url_for("devices"))

    # Change the device
    if request.method == "POST" and request.form.get("edit_device_btn"):
        edit_user_group = request.form.getlist(f"user-group")
        edit_user_group = list(map(int, edit_user_group))
        page_data = {
            "group_id": int(request.form.get(f"device-group")),
            "hostname": request.form.get(f"hostname"),
            "device_id": int(request.form.get(f"edit_device_btn")),
            "new_ipaddress": request.form.get(f"ipaddress"),
            "connection_driver": request.form.get(f"platform"),
            "ssh_port": int(request.form.get(f"port")),
            "credentials_id": int(request.form.get(f"credentials_profile")),
            "is_enabled": True if request.form.get("is_enabled_switch") else False,
            "validation_profile_id": int(request.form.get("validation_profile", 0)),
        }
        if (
            not has_admin_role(session)
            or not can_access_device(session, page_data["device_id"])
            or not _credentials_allowed(page_data["credentials_id"])
        ):
            return _refuse(f"edit device {page_data['device_id']}")
        logger.info(
            f"User: {session['user']} tries to edit the device"
            f" {page_data['new_ipaddress']}"
        )
        driver = page_data["connection_driver"] or ""
        page_data["custom_drivers_switch"] = driver.startswith("custom_")
        if page_data["custom_drivers_switch"]:
            profile_id = parse_id(driver.removeprefix("custom_"))
            if profile_id is None:
                flash("Choose a valid custom driver", "warning")
                return redirect(url_for("devices"))
            page_data["connection_driver"] = str(profile_id)
        if (
            not page_data["hostname"]
            or not page_data["new_ipaddress"]
            or not page_data["connection_driver"]
            or not page_data["ssh_port"]
        ):
            flash("All fields must be filled", "warning")
            return redirect(url_for("devices"))

        if not check_ip(page_data["new_ipaddress"]):
            logger.info(f"The new IP address is incorrect {page_data['new_ipaddress']}")
            flash("The new IP address is incorrect", "warning")
            return redirect(url_for("devices"))

        # Update device data
        result = update_device(**page_data)

        if not result:
            logger.info(f"Update device error {page_data['new_ipaddress']}")
            flash("Update device error", "warning")
            return redirect(url_for("devices"))

        if result and edit_user_group != []:
            old_user_groups: list = get_association_user_and_device(
                user_id=session["user_id"],
                device_id=page_data["device_id"],
            )
            converted_groups_list: list = convert_user_group_in_association_id(
                user_id=session["user_id"],
                device_id=page_data["device_id"],
                user_groups_list=edit_user_group,
            )
            if not collections.Counter(old_user_groups) == collections.Counter(
                converted_groups_list
            ) or not len(edit_user_group) == len(old_user_groups):
                delete_associate_by_list(associate_id=old_user_groups)
                for group in edit_user_group:
                    group_result = create_associate_device_group(
                        device_id=int(page_data["device_id"]),
                        user_group_id=int(group),
                    )
                if not group_result:
                    flash(
                        (
                            f"The {page_data['new_ipaddress']} device was updated, but"
                            " an error occurred when updating user groups"
                        ),
                        "warning",
                    )

                    logger.debug(
                        f"The {page_data['new_ipaddress']} device was updated, but an"
                        " error occurred when updating user groups"
                    )
                    return redirect(url_for("devices"))

            flash("The device has been updated", "success")
            logger.info(f"The device {page_data['new_ipaddress']} has been updated ")
            return redirect(url_for("devices"))
        #
        if result and edit_user_group == []:
            old_user_groups: list = get_association_user_and_device(
                user_id=session["user_id"],
                device_id=page_data["device_id"],
            )
            if not old_user_groups:
                logger.info(
                    f"The device {page_data['new_ipaddress']} has been updated "
                )
                flash("The device has been updated", "success")
                return redirect(url_for("devices"))

            group_result: bool = delete_associate_by_list(associate_id=old_user_groups)
            if not group_result:
                logger.info(
                    f"The device {page_data['new_ipaddress']} has been updated but an"
                    " error occurred while deleting user groups"
                )
                flash(
                    (
                        f"The device {page_data['new_ipaddress']} has been updated but"
                        " an error occurred while deleting user groups"
                    ),
                    "warning",
                )

            logger.info(f"The device {page_data['new_ipaddress']} has been updated ")
            flash("The device has been updated", "success")
            return redirect(url_for("devices"))

    # Render template if get request
    if session["rights"] == "sadmin":
        devices_table = get_devices_env()
        user_groups = get_associate_user_group(user_id=session["user_id"])
    else:
        devices_table = get_devices_by_rights(user_id=session["user_id"])
        user_groups = get_associate_user_group(user_id=session["user_id"])

    # Enrich devices with validation status
    for device in devices_table:
        device_id = device.get("device_id")
        if device_id:
            val_status = get_device_validation_status(device_id)
            device["validation_status"] = val_status.status if val_status else "none"
            device["validation_id"] = val_status.id if val_status else None
            device["validation_enabled"] = device.get("validation_enabled", True)
            if val_status and val_status.status == "failed":
                failed = ValidationResult.query.filter_by(
                    device_validation_id=val_status.id, passed=False
                ).all()
                device["validation_failed_rules"] = ", ".join(
                    r.rule_name for r in failed if r.rule_name
                )
            else:
                device["validation_failed_rules"] = None

    pending_backup_ids = {
        job.device_id
        for job in DeviceBackupJob.query.filter(
            DeviceBackupJob.device_id.in_(
                [device["device_id"] for device in devices_table]
            ),
            DeviceBackupJob.state.in_(PENDING_STATES),
            DeviceBackupJob.updated_at > job_deadline(),
        )
    }
    # Loading the page if a GET request arrives
    return render_template(
        "devices.html",
        devices_env=devices_table,
        pending_backup_ids=pending_backup_ids,
        groups=get_all_devices_group(),
        user_groups=user_groups,
        drivers=drivers,
        custom_drivers=get_all_drivers(),
        devices_menu_active=devices_menu_active,
        credentials_profiles=get_allowed_credentials(user_id=session["user_id"]),
        validation_profiles=get_all_validation_profiles(),
    )


@check_auth
def upload_config_route():
    device_id = request.form.get("device_id")
    if not device_id:
        return jsonify({"status": "error", "message": "Device ID missing"}), 400

    device_id = parse_id(device_id)
    if device_id is None:
        return jsonify({"status": "error", "message": "Invalid device ID"}), 400

    if not can_access_device(session, device_id):
        logger.warning(
            f"User: {session.get('user')} was refused to upload a config for device"
            f" {device_id}"
        )
        return jsonify({"status": "error", "message": "Access denied"}), 403

    uploaded_file = request.files.get("config_file")
    if not uploaded_file:
        return jsonify({"status": "error", "message": "No file provided"}), 400

    try:
        file_content = uploaded_file.read().decode("utf-8")
    except Exception as e:
        logger.error(f"Failed to decode uploaded file: {e}")
        return jsonify({"status": "error", "message": "File encoding error"}), 400

    result = process_uploaded_config(device_id, file_content)
    if result["status"] == "success":
        result["device_row"] = get_device_row_state(device_id)
    return jsonify(result)
