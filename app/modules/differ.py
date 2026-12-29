import difflib


def get_diff_summary(
    old_config: str, new_config: str, max_lines: int = 0
) -> tuple[str, bool]:
    old_lines = old_config.splitlines()
    new_lines = new_config.splitlines()
    diff = difflib.unified_diff(old_lines, new_lines, lineterm="")
    diff_lines = list(diff)
    truncated = False
    if max_lines > 0 and len(diff_lines) > max_lines:
        diff_lines = diff_lines[:max_lines]
        diff_lines.append("... (truncated, see full diff in web interface)")
        truncated = True
    return "\n".join(diff_lines), truncated


def configs_equal(config1: str, config2: str) -> bool:
    if config1 == config2:
        return True
    lines1 = config1.splitlines()
    lines2 = config2.splitlines()
    if len(lines1) != len(lines2):
        return False
    for line1, line2 in zip(lines1, lines2):
        if line1.rstrip() != line2.rstrip():
            return False
    return True
