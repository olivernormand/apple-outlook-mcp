"""
Utility functions for Apple Mail MCP.

Note: there are deliberately no AppleScript escaping helpers here. Values are
passed to osascript as `argv` arguments rather than interpolated into script
text, so user data can never be parsed as code. See
`AppleMailConnector._run_applescript`.
"""

import re

# Field and record separators used to pack AppleScript output. These are ASCII
# control characters that cannot appear in a subject, sender or date, so unlike
# a "|" they can never collide with message content.
FIELD_SEP = "\x1f"
RECORD_SEP = "\x1e"

# Longest string accepted for a single argument. Email bodies can be large, but
# an unbounded value would be passed straight to the osascript process.
MAX_INPUT_LENGTH = 100_000


def sanitize_input(value: object) -> str:
    """
    Coerce a value to a string safe to pass as an osascript argument.

    This is not an escaping function. It only removes NUL bytes (which would
    truncate a C-style argument) and bounds the length.

    Args:
        value: User input value

    Returns:
        Sanitized string

    Examples:
        >>> sanitize_input(None)
        ''
        >>> sanitize_input('a\\x00b')
        'ab'
    """
    if value is None:
        return ""

    s = str(value).replace("\x00", "")

    if len(s) > MAX_INPUT_LENGTH:
        s = s[:MAX_INPUT_LENGTH]

    return s


def validate_email(email: str) -> bool:
    """
    Validate email address format.

    Args:
        email: Email address to validate

    Returns:
        True if valid, False otherwise

    Examples:
        >>> validate_email('a@b.com')
        True
        >>> validate_email('not-an-email')
        False
    """
    pattern = r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$"
    return bool(re.match(pattern, email))


def parse_records(output: str, field_count: int) -> list[list[str]]:
    """
    Parse control-character-delimited AppleScript output into rows of fields.

    Rows with fewer than `field_count` fields are skipped; extra fields are
    folded into the last column so that free-text trailing values (such as a
    message body) survive intact.

    Args:
        output: Raw osascript output
        field_count: Expected number of fields per row

    Returns:
        List of rows, each a list of exactly `field_count` strings

    Examples:
        >>> parse_records('a\\x1fb\\x1ec\\x1fd', 2)
        [['a', 'b'], ['c', 'd']]
        >>> parse_records('a\\x1fb\\x1fc', 2)
        [['a', 'b\\x1fc']]
    """
    rows = []

    for raw_row in output.split(RECORD_SEP):
        if not raw_row:
            continue

        fields = raw_row.split(FIELD_SEP, field_count - 1)
        if len(fields) < field_count:
            continue

        rows.append(fields)

    return rows
