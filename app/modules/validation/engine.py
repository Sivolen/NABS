import re
from typing import Dict, Any

from app.modules.validators import KNOWN_RULE_TYPES, validate_pattern_format

__all__ = ["ValidationEngine", "KNOWN_RULE_TYPES", "validate_pattern_format"]


def _normalize_whitespace(text: str) -> str:
    """
    Collapse any run of whitespace (spaces, tabs, line wraps/newlines) into
    a single space. Lets 'contains'/'section_contains' match text typed as
    one logical line/block even if the device's actual output wraps long
    lines (e.g. long ACL rules) or uses slightly different indentation -
    without the person having to hand-write a regex with \\s+ everywhere.
    """
    return re.sub(r"\s+", " ", text).strip()


class ValidationEngine:
    """
    Pure validation engine. No DB dependencies.
    Validates a configuration string against a list of rules.
    """

    def evaluate_rule(self, rule: Dict[str, Any], config: str) -> Dict[str, Any]:
        """
        Evaluate a single rule against the configuration.
        Returns a dict with 'passed' (bool), 'message' (str).
        """
        rule_type = rule.get("rule_type")
        pattern = rule.get("pattern", "")

        try:
            match rule_type:
                case "contains":
                    result = _normalize_whitespace(pattern) in _normalize_whitespace(
                        config
                    )
                    msg = (
                        f"Found pattern: {pattern}"
                        if result
                        else f"Pattern not found: {pattern}"
                    )
                case "not_contains":
                    result = _normalize_whitespace(
                        pattern
                    ) not in _normalize_whitespace(config)
                    msg = (
                        f"Pattern correctly absent: {pattern}"
                        if result
                        else f"Pattern found (should be absent): {pattern}"
                    )
                case "equals":
                    result = any(
                        line.strip() == pattern.strip() for line in config.splitlines()
                    )
                    msg = (
                        "Matching config line found"
                        if result
                        else "No config line matches exactly"
                    )
                case "starts_with":
                    result = any(
                        line.strip().startswith(pattern) for line in config.splitlines()
                    )
                    msg = (
                        "Matching config line found"
                        if result
                        else "No config line starts with pattern"
                    )
                case "ends_with":
                    result = any(
                        line.strip().endswith(pattern) for line in config.splitlines()
                    )
                    msg = (
                        "Matching config line found"
                        if result
                        else "No config line ends with pattern"
                    )
                case "regex":
                    result = bool(re.search(pattern, config, re.MULTILINE | re.DOTALL))
                    msg = (
                        f"Regex matched: {pattern}"
                        if result
                        else f"Regex not matched: {pattern}"
                    )
                case "section_exists":
                    result, msg = self._check_section_exists(config, pattern)
                case "section_contains":
                    result, msg = self._check_section_contains(config, pattern)
                case "count":
                    result, msg = self._check_count(config, pattern)
                case _:
                    return {
                        "passed": False,
                        "message": f"Unknown rule type: {rule_type}",
                    }
            return {"passed": result, "message": msg}
        except re.error as error:
            return {"passed": False, "message": f"Invalid regex: {error}"}
        except Exception as error:
            return {"passed": False, "message": f"Error evaluating rule: {error}"}

    def _check_section_exists(self, config: str, header: str) -> tuple:
        """
        Check if a section header line exists in the config at all - it
        doesn't need any indented children under it (a bare 'interface
        Loopback0' with nothing configured under it still counts as the
        section existing).
        """
        header = header.strip()
        found = any(line.strip() == header for line in config.splitlines())
        return found, f"Section '{header}' {'found' if found else 'not found'}"

    def _check_section_contains(self, config: str, pattern_str: str) -> tuple:
        """
        Check if a section contains specific content.
        Works for both indented sections (Cisco style) and flat sections (ACL).
        pattern_str should be 'header\ncontent'.
        """
        parts = pattern_str.split("\n", 1)
        if len(parts) != 2:
            return (
                False,
                "Invalid pattern format for section_contains: expected 'header\ncontent'",
            )

        header, content = parts
        header = header.strip()
        content_normalized = _normalize_whitespace(content)

        section_lines = []

        # Заголовки, которые начинают новую секцию
        section_headers = (
            "acl number",
            "interface",
            "ip access-list",
            "route-map",
            "policy-map",
            "class-map",
            "vlan",
            "spanning-tree",
            "bridge-domain",
            "evpn vpn-instance",
            "traffic classifier",
            "traffic behavior",
            "traffic policy",
        )

        for line in config.splitlines():
            stripped = line.strip()
            if stripped == header:
                section_lines = [line]
                continue
            if not section_lines:
                continue
            if stripped.startswith(section_headers):
                break
            section_lines.append(line)

        section_text = "\n".join(section_lines)
        section_normalized = _normalize_whitespace(section_text)
        found = bool(section_lines) and content_normalized in section_normalized

        return (
            found,
            f"Content in section '{header}' {'found' if found else 'not found'}",
        )

    def _check_count(self, config: str, pattern_str: str) -> tuple:
        """
        Check if a pattern appears at least N times.
        pattern_str should be 'pattern\nmin_count'.
        """
        parts = pattern_str.split("\n", 1)
        if len(parts) != 2:
            return (
                False,
                "Invalid pattern format for count: expected 'pattern\\nmin_count'",
            )

        pattern, min_count_str = parts
        try:
            min_count = int(min_count_str.strip())
        except ValueError:
            return False, "Invalid min_count value"

        count = config.count(pattern)
        passed = count >= min_count
        return passed, f"Found {count} occurrences (min: {min_count})"
