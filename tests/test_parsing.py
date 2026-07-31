"""
Tests for output parsing and the delete/permanent contract.
"""

import pytest

from apple_outlook_mcp.mail_connector import AppleMailConnector
from apple_outlook_mcp.utils import FIELD_SEP, RECORD_SEP, parse_records, sanitize_input


def rows(*records):
    """Build delimited osascript output from field tuples."""
    return RECORD_SEP.join(FIELD_SEP.join(r) for r in records)


@pytest.fixture
def fake():
    """Connector returning a canned osascript response."""

    def build(output):
        class Fake(AppleMailConnector):
            def _run_applescript(self, script, args=None):
                self.last_args = args or []
                return output

        return Fake()

    return build


# ---------------------------------------------------------------------------
# Delimiter collisions
# ---------------------------------------------------------------------------


def test_subject_containing_pipe_does_not_shift_fields(fake):
    """The old "|"-joined format corrupted every field after a piped subject."""
    conn = fake(rows(("42", "Newsletter | Weekly | Digest", "a@b.com", "today", "true")))

    msg = conn.search_messages(account="Home")[0]

    assert msg["id"] == "42"
    assert msg["subject"] == "Newsletter | Weekly | Digest"
    assert msg["sender"] == "a@b.com"
    assert msg["read_status"] is True


def test_subject_containing_newline_does_not_split_records(fake):
    """Records are separated by \\x1e, so newlines in a subject are safe."""
    conn = fake(rows(("42", "Line one\nLine two", "a@b.com", "today", "false")))

    messages = conn.search_messages(account="Home")

    assert len(messages) == 1
    assert messages[0]["subject"] == "Line one\nLine two"
    assert messages[0]["read_status"] is False


def test_message_body_may_contain_the_field_separator(fake):
    """Trailing free text absorbs extra separators rather than being truncated."""
    body = f"body with {FIELD_SEP} inside"
    conn = fake(rows(("42", "subj", "a@b.com", "today", "true", "false", body)))

    assert conn.get_message("42")["content"] == body


def test_parse_records_skips_short_rows():
    assert parse_records(rows(("a", "b"), ("c",)), 2) == [["a", "b"]]


def test_sanitize_input_strips_nul_bytes():
    """NUL would truncate an argv value mid-string."""
    assert sanitize_input("safe\x00injected") == "safeinjected"


# ---------------------------------------------------------------------------
# Delete semantics
# ---------------------------------------------------------------------------


def test_permanent_flag_travels_as_data_and_drives_a_purge():
    """
    Regression: the old code branched on `permanent` to build two byte-identical
    scripts, so the flag did nothing. The flag is now argv data, meaning the
    script text is identical by design; what must differ is the argument, and
    the script must actually act on it.
    """
    seen = {}

    class Spy(AppleMailConnector):
        def _run_applescript(self, script, args=None):
            seen[args[0]] = script
            return rows(("1", "1"))

    conn = Spy()
    conn.delete_messages(["1"], permanent=False)
    conn.delete_messages(["1"], permanent=True)

    assert set(seen) == {"0", "1"}, "permanent must change the argument passed"

    script = seen["1"]
    assert 'if permanentFlag is "1" then' in script, "script must branch on the flag"
    assert "delete doomed" in script, "purge step missing"
    assert "whose message id is stableId" in script, "purge must re-find by stable ID"


def test_permanent_delete_reports_purged_separately(fake):
    """A purge that silently failed must not be reported as permanent deletion."""
    conn = fake(rows(("3", "1")))

    counts = conn.delete_messages(["1", "2", "3"], permanent=True)

    assert counts == {"trashed": 3, "purged": 1}


def test_delete_with_no_ids_runs_nothing(fake):
    conn = fake("")
    assert conn.delete_messages([]) == {"trashed": 0, "purged": 0}


# ---------------------------------------------------------------------------
# Lookup scoping
# ---------------------------------------------------------------------------


def test_hints_are_passed_for_direct_lookup(fake):
    """Account and mailbox hints avoid the O(accounts x mailboxes) scan."""
    conn = fake(rows(("1", "s", "f", "d", "true", "false", "body")))

    conn.get_message("1", account="Home", mailbox="Inbox")

    assert conn.last_args == ["1", "Home", "Inbox"]


def test_missing_hints_become_empty_strings(fake):
    conn = fake(rows(("1", "s", "f", "d", "true", "false", "body")))

    conn.get_message("1")

    assert conn.last_args == ["1", "", ""]


def test_search_results_carry_their_location(fake):
    """Results include account/mailbox so callers can thread hints through."""
    conn = fake(rows(("42", "s", "f", "d", "true")))

    msg = conn.search_messages(account="Home", mailbox="Archive")[0]

    assert msg["account"] == "Home"
    assert msg["mailbox"] == "Archive"
