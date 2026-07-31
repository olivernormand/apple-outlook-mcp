"""
Regression tests for AppleScript injection.

The guarantee under test: user-supplied values never appear in script text.
They are passed as osascript argv arguments, so they cannot be parsed as code.
"""

import pytest

from apple_outlook_mcp.mail_connector import AppleMailConnector

# Payloads that would execute or alter behaviour if interpolated into a script.
PAYLOADS = [
    '1 or true',
    '" & (do shell script "echo pwned") & "',
    '1, 2, every message of mb',
    '1\nend tell\ntell application "Finder"\ndelete every item\n',
    "'; delete every message of mb --",
]


@pytest.fixture
def spy():
    """Connector that records (script, args) instead of running osascript."""

    class Spy(AppleMailConnector):
        def __init__(self):
            super().__init__()
            self.calls = []

        def _run_applescript(self, script, args=None):
            self.calls.append((script, args or []))
            return ""

    return Spy()


@pytest.mark.parametrize("payload", PAYLOADS)
def test_payload_never_reaches_script_text(spy, payload):
    """Every entry point must carry hostile input in argv, not in the script."""
    # Only script generation is under test. The spy returns no output, so
    # parsing legitimately fails downstream; that must not stop the sweep.
    entry_points = [
        lambda: spy.search_messages(
            account=payload, mailbox=payload, subject_contains=payload
        ),
        lambda: spy.list_mailboxes(payload),
        lambda: spy.get_message("1", account=payload, mailbox=payload),
        lambda: spy.get_attachments("1", account=payload),
        lambda: spy.create_draft(subject=payload, body=payload),
        lambda: spy.create_reply_draft("1", body=payload),
        lambda: spy.send_draft(payload),
    ]
    for call in entry_points:
        try:
            call()
        except Exception:
            pass

    assert len(spy.calls) == len(entry_points), "an entry point generated no script"

    for script, args in spy.calls:
        assert payload not in script, f"payload leaked into script text:\n{script}"
        assert payload in args, "payload should have been passed as an argument"


def test_delete_rejects_non_numeric_ids(spy):
    """IDs are coerced to integers in AppleScript; reject junk before we get there."""
    for payload in PAYLOADS:
        with pytest.raises(ValueError, match="numeric"):
            spy.delete_messages([payload])

    assert spy.calls == [], "no script should run for invalid IDs"


def test_delete_passes_ids_as_arguments(spy):
    """Numeric IDs go through argv, not a joined string in the script body."""
    spy.delete_messages(["101", "202"], permanent=False)

    script, args = spy.calls[0]
    assert "101" in args and "202" in args
    assert "101" not in script and "202" not in script
    # The old implementation built "set idList to {101, 202}".
    assert "set idList" not in script


def test_forward_rejects_malformed_recipients(spy):
    """Recipient validation happens before any script runs."""
    with pytest.raises(ValueError, match="Invalid TO email"):
        spy.create_forward_draft("1", to=['" & (do shell script "id") & "'])

    assert spy.calls == []


def test_create_draft_validates_recipients_like_forward(spy):
    """create_draft previously validated nothing while forward validated everything."""
    with pytest.raises(ValueError, match="Invalid TO email"):
        spy.create_draft(subject="s", body="b", to=["not-an-email"])

    with pytest.raises(ValueError, match="Invalid CC email"):
        spy.create_draft(subject="s", body="b", to=["a@b.com"], cc=["bad"])

    with pytest.raises(ValueError, match="Invalid BCC email"):
        spy.create_draft(subject="s", body="b", to=["a@b.com"], bcc=["bad"])

    assert spy.calls == []
