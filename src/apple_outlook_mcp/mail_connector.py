"""
AppleScript-argOffsetd connector for Apple Mail.

All user-supplied values are passed to osascript as `argv` arguments and read
inside the script via `on run argv`. Nothing is interpolated into script text,
so message subjects, bodies and IDs can never be parsed as AppleScript code.
The only values formatted into a script are structural fragments this module
chooses itself (variable names and fixed comparison operators).
"""

import logging
import subprocess
from typing import Any

from .exceptions import (
    MailAccountNotFoundError,
    MailAppleScriptError,
    MailMailboxNotFoundError,
    MailMessageNotFoundError,
)
from .utils import parse_records, sanitize_input, validate_email

logger = logging.getLogger(__name__)

# Emitted at the top of every script so AppleScript can build delimited output
# using the same separators the Python side parses with.
SEPARATOR_PREAMBLE = """
    set FS to character id 31
    set RS to character id 30
"""


def _locate_message_script(body: str) -> str:
    """
    Build a script that binds `msg` to the message named by argv, then runs `body`.

    argv layout is fixed: item 1 is the message ID, item 2 an account hint and
    item 3 a mailbox hint (either may be an empty string to widen the search).
    Supplying both hints turns an O(accounts x mailboxes) scan into a direct
    lookup.

    Args:
        body: AppleScript statements to run with `msg` bound

    Returns:
        Complete `on run argv` script
    """
    return f"""
on run argv
    set targetId to (item 1 of argv) as integer
    set accountHint to item 2 of argv
    set mailboxHint to item 3 of argv
{SEPARATOR_PREAMBLE}
    tell application "Mail"
        if accountHint is not "" and mailboxHint is not "" then
            set msg to (first message of mailbox mailboxHint of account accountHint whose id is targetId)
{body}
        end if

        repeat with acc in accounts
            if accountHint is "" or (name of acc) is accountHint then
                repeat with mb in mailboxes of acc
                    try
                        set msg to (first message of mb whose id is targetId)
{body}
                    end try
                end repeat
            end if
        end repeat

        error "Message not found"
    end tell
end run
"""


class AppleMailConnector:
    """Interface to Apple Mail via AppleScript."""

    def __init__(self, timeout: int = 60) -> None:
        """
        Initialize the Mail connector.

        Args:
            timeout: Timeout in seconds for AppleScript operations
        """
        self.timeout = timeout

    def _run_applescript(self, script: str, args: list[str] | None = None) -> str:
        """
        Execute AppleScript and return output.

        Args:
            script: AppleScript code, using `on run argv` when args are supplied
            args: Values bound to argv. Passed as process arguments, never
                interpolated into the script, so they cannot become code.

        Returns:
            Script output as string

        Raises:
            MailAppleScriptError: If script execution fails
            MailAccountNotFoundError: If account not found
            MailMailboxNotFoundError: If mailbox not found
            MailMessageNotFoundError: If message not found
        """
        command = ["/usr/bin/osascript", "-"]
        if args:
            command.extend(sanitize_input(a) for a in args)

        try:
            logger.debug(f"Executing AppleScript with {len(args or [])} argument(s)")

            result = subprocess.run(
                command,
                input=script,
                text=True,
                capture_output=True,
                timeout=self.timeout,
            )

            if result.returncode != 0:
                error_msg = result.stderr.strip()
                logger.error(f"AppleScript error: {error_msg}")

                if "Can't get account" in error_msg:
                    raise MailAccountNotFoundError(error_msg)
                elif "Can't get mailbox" in error_msg:
                    raise MailMailboxNotFoundError(error_msg)
                elif "Message not found" in error_msg or "Can't get message" in error_msg:
                    raise MailMessageNotFoundError(error_msg)
                else:
                    raise MailAppleScriptError(error_msg)

            return result.stdout.strip()

        except subprocess.TimeoutExpired:
            raise MailAppleScriptError(
                f"Script execution timeout after {self.timeout}s"
            ) from None

    def list_accounts(self) -> list[dict[str, Any]]:
        """
        List all mail accounts.

        Returns:
            List of dicts with `name` and `email_addresses`
        """
        script = f"""
on run argv
{SEPARATOR_PREAMBLE}
    tell application "Mail"
        set output to ""
        repeat with acc in accounts
            set addrs to ""
            -- Bind the list locally first: iterating the app reference
            -- directly yields elements that cannot be coerced to text.
            set addrList to (email addresses of acc)
            repeat with i from 1 to count of addrList
                set addrs to addrs & (item i of addrList as text) & " "
            end repeat
            set output to output & (name of acc) & FS & addrs & RS
        end repeat
        return output
    end tell
end run
"""
        result = self._run_applescript(script)

        return [
            {"name": name, "email_addresses": addrs.split()}
            for name, addrs in parse_records(result, 2)
        ]

    def list_mailboxes(self, account: str) -> list[dict[str, Any]]:
        """
        List all mailboxes for an account.

        Args:
            account: Account name

        Returns:
            List of dicts with `name` and `unread_count`

        Raises:
            MailAccountNotFoundError: If account doesn't exist
        """
        script = f"""
on run argv
    set accountName to item 1 of argv
{SEPARATOR_PREAMBLE}
    tell application "Mail"
        set output to ""
        repeat with mb in mailboxes of account accountName
            set output to output & (name of mb) & FS & (unread count of mb) & RS
        end repeat
        return output
    end tell
end run
"""
        result = self._run_applescript(script, [account])

        return [
            {"name": name, "unread_count": int(count) if count.isdigit() else 0}
            for name, count in parse_records(result, 2)
        ]

    def search_messages(
        self,
        account: str,
        mailbox: str = "Inbox",
        sender_contains: str | None = None,
        subject_contains: str | None = None,
        read_status: bool | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """
        Search for messages matching criteria.

        Args:
            account: Account name
            mailbox: Mailbox name (default: "Inbox")
            sender_contains: Filter by sender
            subject_contains: Filter by subject
            read_status: Filter by read status (True=read, False=unread)
            limit: Maximum results

        Returns:
            List of message dicts

        Raises:
            MailAccountNotFoundError: If account doesn't exist
            MailMailboxNotFoundError: If mailbox doesn't exist
        """
        # Conditions reference argv-bound variable names, never the values
        # themselves, so the filter text is entirely of our own making.
        conditions = []
        if sender_contains:
            conditions.append("sender contains senderFilter")
        if subject_contains:
            conditions.append("subject contains subjectFilter")
        if read_status is not None:
            conditions.append(f"read status is {str(read_status).lower()}")

        if conditions:
            selector = f"(every message of mailboxRef whose {' and '.join(conditions)})"
        else:
            selector = "(every message of mailboxRef)"

        script = f"""
on run argv
    set accountName to item 1 of argv
    set mailboxName to item 2 of argv
    set senderFilter to item 3 of argv
    set subjectFilter to item 4 of argv
    set limitVal to (item 5 of argv) as integer
{SEPARATOR_PREAMBLE}
    tell application "Mail"
        set mailboxRef to mailbox mailboxName of account accountName
        set allMessages to {selector}

        set msgCount to count of allMessages
        if limitVal > 0 and msgCount > limitVal then
            set msgCount to limitVal
        end if
        if msgCount is 0 then
            return ""
        end if

        set output to ""
        repeat with i from 1 to msgCount
            set msg to item i of allMessages
            try
                set output to output & (id of msg as text) & FS & (subject of msg) & FS & (sender of msg) & FS & (date received of msg as text) & FS & (read status of msg as text) & RS
            end try
        end repeat
        return output
    end tell
end run
"""
        result = self._run_applescript(
            script,
            [
                account,
                mailbox,
                sender_contains or "",
                subject_contains or "",
                str(limit or 0),
            ],
        )

        return [
            {
                "id": row[0],
                "subject": row[1],
                "sender": row[2],
                "date_received": row[3],
                "read_status": row[4].lower() == "true",
                "account": account,
                "mailbox": mailbox,
            }
            for row in parse_records(result, 5)
        ]

    def get_message(
        self,
        message_id: str,
        include_content: bool = True,
        account: str | None = None,
        mailbox: str | None = None,
    ) -> dict[str, Any]:
        """
        Get full message details.

        Args:
            message_id: Message ID
            include_content: Include message body
            account: Account hint, narrowing the search
            mailbox: Mailbox hint. With `account`, makes the lookup direct.

        Returns:
            Message dict

        Raises:
            MailMessageNotFoundError: If message doesn't exist
        """
        content_expr = "(content of msg)" if include_content else '""'

        body = f"""
            return (id of msg as text) & FS & (subject of msg) & FS & (sender of msg) & FS & (date received of msg as text) & FS & (read status of msg as text) & FS & (flagged status of msg as text) & FS & {content_expr}
"""
        script = _locate_message_script(body)

        result = self._run_applescript(
            script, [message_id, account or "", mailbox or ""]
        )

        rows = parse_records(result, 7)
        if not rows:
            raise MailMessageNotFoundError(f"Could not parse message: {message_id}")

        row = rows[0]
        return {
            "id": row[0],
            "subject": row[1],
            "sender": row[2],
            "date_received": row[3],
            "read_status": row[4].lower() == "true",
            "flagged": row[5].lower() == "true",
            "content": row[6],
        }

    def get_attachments(
        self,
        message_id: str,
        account: str | None = None,
        mailbox: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Get list of attachments from a message.

        Args:
            message_id: Message ID
            account: Account hint, narrowing the search
            mailbox: Mailbox hint. With `account`, makes the lookup direct.

        Returns:
            List of attachment dicts

        Raises:
            MailMessageNotFoundError: If message doesn't exist
        """
        body = """
            set output to ""
            repeat with att in (mail attachments of msg)
                set output to output & (name of att) & FS & (MIME type of att) & FS & (file size of att) & FS & (downloaded of att as text) & RS
            end repeat
            return output
"""
        script = _locate_message_script(body)

        result = self._run_applescript(
            script, [message_id, account or "", mailbox or ""]
        )

        return [
            {
                "name": row[0],
                "mime_type": row[1],
                "size": int(row[2]) if row[2].isdigit() else 0,
                "downloaded": row[3].lower() == "true",
            }
            for row in parse_records(result, 4)
        ]

    def delete_messages(
        self,
        message_ids: list[str],
        permanent: bool = False,
        account: str | None = None,
    ) -> dict[str, int]:
        """
        Delete messages, optionally purging them from Trash afterwards.

        Args:
            message_ids: List of message IDs to delete
            permanent: If True, also remove the message from Trash
            account: Account hint, narrowing the search

        Returns:
            Dict with `trashed` and `purged` counts. `purged` is the number of
            messages actually removed from Trash, which may be lower than
            `trashed` if Mail could not locate them there afterwards.

        Raises:
            ValueError: If any ID is not numeric
        """
        if not message_ids:
            return {"trashed": 0, "purged": 0}

        # IDs are coerced to int in AppleScript; failing fast here gives a
        # clearer error than an osascript coercion failure.
        for message_id in message_ids:
            if not str(message_id).strip().lstrip("-").isdigit():
                raise ValueError(f"Message ID must be numeric, got: {message_id!r}")

        # Purging re-finds the message in Trash by its stable RFC-822 header,
        # since the volatile integer ID changes when the message moves.
        purge_block = """
                        if permanentFlag is "1" then
                            try
                                set trashBox to mailbox "Deleted Items" of acc
                                set doomed to (first message of trashBox whose message id is stableId)
                                delete doomed
                                set purgedCount to purgedCount + 1
                            end try
                        end if
"""

        script = f"""
on run argv
    set permanentFlag to item 1 of argv
    set accountHint to item 2 of argv
    set trashedCount to 0
    set purgedCount to 0
{SEPARATOR_PREAMBLE}
    tell application "Mail"
        repeat with i from 3 to (count of argv)
            set targetId to (item i of argv) as integer
            repeat with acc in accounts
                if accountHint is "" or (name of acc) is accountHint then
                    repeat with mb in mailboxes of acc
                        try
                            set msg to (first message of mb whose id is targetId)
                            set stableId to message id of msg
                            delete msg
                            set trashedCount to trashedCount + 1
{purge_block}
                        end try
                    end repeat
                end if
            end repeat
        end repeat
        return (trashedCount as text) & FS & (purgedCount as text)
    end tell
end run
"""
        result = self._run_applescript(
            script,
            ["1" if permanent else "0", account or "", *[str(m) for m in message_ids]],
        )

        rows = parse_records(result, 2)
        if not rows:
            return {"trashed": 0, "purged": 0}

        trashed, purged = rows[0]
        return {
            "trashed": int(trashed) if trashed.isdigit() else 0,
            "purged": int(purged) if purged.isdigit() else 0,
        }

    def create_draft(
        self,
        subject: str,
        body: str,
        to: list[str] | None = None,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        visible: bool = False,
    ) -> str:
        """
        Create a new email draft.

        Args:
            subject: Email subject
            body: Email body
            to: List of To recipients
            cc: List of CC recipients
            bcc: List of BCC recipients
            visible: If True, open a compose window

        Returns:
            Draft message ID. Note this is Mail's volatile outgoing-message
            index, not a stable identifier.

        Raises:
            ValueError: If any recipient address is malformed
            MailAppleScriptError: If draft creation fails
        """
        recipients = self._validated_recipients(to, cc, bcc)

        script = f"""
on run argv
    set theSubject to item 1 of argv
    set theBody to item 2 of argv
    set toCount to (item 3 of argv) as integer
    set ccCount to (item 4 of argv) as integer
    set bccCount to (item 5 of argv) as integer
{SEPARATOR_PREAMBLE}
    tell application "Mail"
        set theMessage to make new outgoing message with properties {{subject:theSubject, content:theBody, visible:{str(visible).lower()}}}
        set argOffset to 5
        tell theMessage
            repeat with i from 1 to toCount
                make new to recipient with properties {{address:(item (argOffset + i) of argv)}}
            end repeat
            set argOffset to argOffset + toCount
            repeat with i from 1 to ccCount
                make new cc recipient with properties {{address:(item (argOffset + i) of argv)}}
            end repeat
            set argOffset to argOffset + ccCount
            repeat with i from 1 to bccCount
                make new bcc recipient with properties {{address:(item (argOffset + i) of argv)}}
            end repeat
        end tell
        return id of theMessage as text
    end tell
end run
"""
        return self._run_applescript(
            script,
            [
                subject,
                body,
                str(len(recipients["to"])),
                str(len(recipients["cc"])),
                str(len(recipients["bcc"])),
                *recipients["to"],
                *recipients["cc"],
                *recipients["bcc"],
            ],
        )

    def create_reply_draft(
        self,
        message_id: str,
        body: str,
        reply_all: bool = False,
        account: str | None = None,
        mailbox: str | None = None,
    ) -> str:
        """
        Create a reply draft to an existing message.

        Mail always opens a compose window for replies; its documented
        `opening window` parameter has no effect, so no flag is offered.

        Args:
            message_id: ID of message to reply to
            body: Reply body text
            reply_all: If True, reply to all recipients
            account: Account hint, narrowing the search
            mailbox: Mailbox hint. With `account`, makes the lookup direct.

        Returns:
            Draft message ID

        Raises:
            MailMessageNotFoundError: If original message doesn't exist
        """
        # `reply to all` is a parameter of `reply`, not a separate command.
        reply_expr = (
            "reply msg reply to all true" if reply_all else "reply msg"
        )

        body_script = f"""
            set replyMsg to ({reply_expr})
            set content of replyMsg to (item 4 of argv)
            return id of replyMsg as text
"""
        script = _locate_message_script(body_script)

        return self._run_applescript(
            script, [message_id, account or "", mailbox or "", body]
        )

    def create_forward_draft(
        self,
        message_id: str,
        to: list[str],
        body: str = "",
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        account: str | None = None,
        mailbox: str | None = None,
    ) -> str:
        """
        Create a forward draft to recipients.

        Mail always opens a compose window for forwards; its documented
        `opening window` parameter has no effect, so no flag is offered.

        Args:
            message_id: ID of message to forward
            to: List of recipient email addresses
            body: Optional text to add before the forwarded content
            cc: Optional CC recipients
            bcc: Optional BCC recipients
            account: Account hint, narrowing the search
            mailbox: Mailbox hint. With `account`, makes the lookup direct.

        Returns:
            Draft message ID

        Raises:
            ValueError: If no recipients given or an address is malformed
            MailMessageNotFoundError: If original message doesn't exist
        """
        if not to:
            raise ValueError("At least one recipient required")

        recipients = self._validated_recipients(to, cc, bcc)

        body_script = """
            set fwdMsg to (forward msg)
            set extraBody to item 4 of argv
            if extraBody is not "" then
                set content of fwdMsg to extraBody & return & return & (content of fwdMsg)
            end if
            set toCount to (item 5 of argv) as integer
            set ccCount to (item 6 of argv) as integer
            set bccCount to (item 7 of argv) as integer
            set argOffset to 7
            tell fwdMsg
                repeat with i from 1 to toCount
                    make new to recipient with properties {address:(item (argOffset + i) of argv)}
                end repeat
                set argOffset to argOffset + toCount
                repeat with i from 1 to ccCount
                    make new cc recipient with properties {address:(item (argOffset + i) of argv)}
                end repeat
                set argOffset to argOffset + ccCount
                repeat with i from 1 to bccCount
                    make new bcc recipient with properties {address:(item (argOffset + i) of argv)}
                end repeat
            end tell
            return id of fwdMsg as text
"""
        script = _locate_message_script(body_script)

        return self._run_applescript(
            script,
            [
                message_id,
                account or "",
                mailbox or "",
                body,
                str(len(recipients["to"])),
                str(len(recipients["cc"])),
                str(len(recipients["bcc"])),
                *recipients["to"],
                *recipients["cc"],
                *recipients["bcc"],
            ],
        )

    def send_draft(self, draft_id: str) -> bool:
        """
        Send an existing draft/outgoing message.

        Args:
            draft_id: ID of the draft to send

        Returns:
            True if sent successfully

        Raises:
            MailMessageNotFoundError: If draft doesn't exist
            MailAppleScriptError: If send fails
        """
        script = """
on run argv
    set targetId to item 1 of argv
    tell application "Mail"
        repeat with msg in outgoing messages
            if (id of msg as text) is targetId then
                send msg
                return "sent"
            end if
        end repeat
        error "Message not found"
    end tell
end run
"""
        return self._run_applescript(script, [draft_id]) == "sent"

    @staticmethod
    def _validated_recipients(
        to: list[str] | None,
        cc: list[str] | None,
        bcc: list[str] | None,
    ) -> dict[str, list[str]]:
        """
        Validate every recipient address across all three fields.

        Args:
            to: To recipients
            cc: CC recipients
            bcc: BCC recipients

        Returns:
            Dict of field name to validated address list

        Raises:
            ValueError: If any address is malformed
        """
        fields = {"to": to or [], "cc": cc or [], "bcc": bcc or []}

        for field, addresses in fields.items():
            for address in addresses:
                if not validate_email(address):
                    raise ValueError(
                        f"Invalid {field.upper()} email address: {address}"
                    )

        return fields
