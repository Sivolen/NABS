import json
import re


def driver_commands(stored):
    """Read a structured profile or a legacy comma-separated command list."""
    if not stored:
        return []
    if stored.startswith("{"):
        profile = json.loads(stored)
        return [*profile["prepare"], profile["read_config"]]
    return [command.strip() for command in stored.split(",") if command.strip()]


def encode_driver_commands(prepare, read_config):
    try:
        commands = json.loads(prepare or "[]")
    except ValueError as exc:
        raise ValueError("Invalid preparation commands") from exc
    if not isinstance(commands, list) or any(
        not isinstance(cmd, str) for cmd in commands
    ):
        raise ValueError("Invalid preparation commands")
    commands = [cmd.strip() for cmd in commands if cmd.strip()]
    read_config = (read_config or "").strip()
    if not read_config:
        raise ValueError("A command to read the configuration is required")
    if len(commands) > 30:
        raise ValueError("Use at most 30 preparation commands")
    for command in [*commands, read_config]:
        if len(command) > 1000 or re.search(r"[;&|`$\n\r]", command):
            raise ValueError(
                "Commands must be a single line of at most 1000 characters without shell separators"
            )
    return json.dumps(
        {"prepare": commands, "read_config": read_config}, ensure_ascii=False
    )


KNOWN_RULE_TYPES = (
    "contains",
    "not_contains",
    "equals",
    "starts_with",
    "ends_with",
    "regex",
    "section_exists",
    "section_contains",
    "count",
)


def validate_pattern_format(rule_type: str, pattern: str):
    """
    Format-only check: is this pattern well-formed for this rule_type?
    Doesn't check whether it would actually match anything - just whether
    it's syntactically usable, so mistakes (missing second line, bad regex,
    non-numeric count) get caught when the rule is saved, not the first
    time it's ever run against a real device.

    Returns an error message string, or None if the pattern looks fine.
    """
    if rule_type not in KNOWN_RULE_TYPES:
        return f"Unknown rule type: {rule_type}"
    if not pattern or not pattern.strip():
        return "Pattern cannot be empty"

    if rule_type == "regex":
        try:
            re.compile(pattern)
        except re.error as e:
            return f"Invalid regex: {e}"

    elif rule_type == "section_contains":
        parts = pattern.split("\n", 1)
        if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
            return (
                "section_contains needs two lines: the section header on "
                "line 1, the required content on line 2 (and beyond)"
            )

    elif rule_type == "count":
        parts = pattern.split("\n", 1)
        if len(parts) != 2 or not parts[0].strip():
            return (
                "count needs two lines: the text to count on line 1, the "
                "minimum number of occurrences on line 2"
            )
        try:
            int(parts[1].strip())
        except ValueError:
            return "count's second line must be a whole number (minimum occurrences)"

    return None
