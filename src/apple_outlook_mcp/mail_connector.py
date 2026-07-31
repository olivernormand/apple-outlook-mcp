"""
AppleScript-based connector for Apple Mail.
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
from .utils import escape_applescript_string, sanitize_input

logger = logging.getLogger(__name__)


class AppleMailConnector:
    """Interface to Apple Mail via AppleScript."""

    def __init__(self, timeout: int = 60) -> None:
        """
        Initialize the Mail connector.

        Args:
            timeout: Timeout in seconds for AppleScript operations
        """
        self.timeout = timeout

    def _run_applescript(self, script: str) -> str:
        """
        Execute AppleScript and return output.

        Args:
            script: AppleScript code to execute

        Returns:
            Script output as string

        Raises:
            MailAppleScriptError: If script execution fails
            MailAccountNotFoundError: If account not found
            MailMailboxNotFoundError: If mailbox not found
            MailMessageNotFoundError: If message not found
        """
        try:
            logger.debug(f"Executing AppleScript: {script[:200]}...")

            result = subprocess.run(
                ["/usr/bin/osascript", "-"],
                input=script,
                text=True,
                capture_output=True,
                timeout=self.timeout,
            )

            if result.returncode != 0:
                error_msg = result.stderr.strip()
                logger.error(f"AppleScript error: {error_msg}")

                # Parse error and raise appropriate exception
                if "Can't get account" in error_msg:
                    raise MailAccountNotFoundError(error_msg)
                elif "Can't get mailbox" in error_msg:
                    raise MailMailboxNotFoundError(error_msg)
                elif "Can't get message" in error_msg:
                    raise MailMessageNotFoundError(error_msg)
                else:
                    raise MailAppleScriptError(error_msg)

            output = result.stdout.strip()
            logger.debug(f"AppleScript output: {output[:200]}...")
            return output

        except subprocess.TimeoutExpired:
            raise MailAppleScriptError(f"Script execution timeout after {self.timeout}s")
        except Exception as e:
            if isinstance(e, (MailAccountNotFoundError, MailMailboxNotFoundError,
                            MailMessageNotFoundError, MailAppleScriptError)):
                raise
            raise MailAppleScriptError(f"Unexpected error: {str(e)}")

    def list_accounts(self) -> list[dict[str, Any]]:
        """
        List all mail accounts.

        Returns:
            List of account dictionaries with name and email addresses
        """
        script = """
        tell application "Mail"
            set accountList to {}
            repeat with acc in accounts
                set accountInfo to {accountName:(name of acc), emailAddresses:(email addresses of acc)}
                set end of accountList to accountInfo
            end repeat

            -- Convert to JSON-like format
            set output to ""
            repeat with acc in accountList
                set output to output & "{name:'" & accountName of acc & "',emails:["
                repeat with addr in emailAddresses of acc
                    set output to output & "'" & addr & "',"
                end repeat
                set output to output & "]}|"
            end repeat

            return output
        end tell
        """

        result = self._run_applescript(script)

        # Parse the result
        accounts = []
        for account_str in result.split("|"):
            if not account_str:
                continue
            # Simple parsing - in production, use more robust parsing
            # For now, we'll return raw result and handle in tools
            accounts.append({"raw": account_str})

        return accounts

    def list_mailboxes(self, account: str) -> list[dict[str, Any]]:
        """
        List all mailboxes for an account.

        Args:
            account: Account name

        Returns:
            List of mailbox dictionaries

        Raises:
            MailAccountNotFoundError: If account doesn't exist
        """
        account_safe = escape_applescript_string(sanitize_input(account))

        script = f"""
        tell application "Mail"
            set accountRef to account "{account_safe}"
            set mailboxList to {{}}

            repeat with mb in mailboxes of accountRef
                set mbInfo to {{mbName:(name of mb), unreadCount:(unread count of mb)}}
                set end of mailboxList to mbInfo
            end repeat

            return mailboxList
        end tell
        """

        result = self._run_applescript(script)

        # TODO: Parse AppleScript records properly
        # For now return raw
        return [{"raw": result}]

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
            List of message dictionaries

        Raises:
            MailAccountNotFoundError: If account doesn't exist
            MailMailboxNotFoundError: If mailbox doesn't exist
        """
        account_safe = escape_applescript_string(sanitize_input(account))
        mailbox_safe = escape_applescript_string(sanitize_input(mailbox))

        # Build whose clause - only add if we have conditions
        conditions = []
        if sender_contains:
            sender_safe = escape_applescript_string(sanitize_input(sender_contains))
            conditions.append(f'sender contains "{sender_safe}"')

        if subject_contains:
            subject_safe = escape_applescript_string(sanitize_input(subject_contains))
            conditions.append(f'subject contains "{subject_safe}"')

        if read_status is not None:
            status = "true" if read_status else "false"
            conditions.append(f"read status is {status}")

        # Build the whose clause - only add if we have conditions
        has_filter = len(conditions) > 0
        whose_clause = " and ".join(conditions) if has_filter else ""

        # Build limit value for AppleScript
        limit_val = limit if limit else 0

        script = f"""
        tell application "Mail"
            set accountRef to account "{account_safe}"
            set mailboxRef to mailbox "{mailbox_safe}" of accountRef

            -- Get messages (with or without filter)
            if {str(has_filter).lower()} then
                set allMessages to (every message of mailboxRef whose {whose_clause if has_filter else "true"})
            else
                set allMessages to every message of mailboxRef
            end if

            -- Apply limit if specified
            set msgCount to count of allMessages
            set limitVal to {limit_val}
            if limitVal > 0 and msgCount > limitVal then
                set msgCount to limitVal
            end if

            -- Handle empty mailbox
            if msgCount is 0 then
                return ""
            end if

            set resultList to {{}}
            repeat with i from 1 to msgCount
                set msg to item i of allMessages
                try
                    set msgId to id of msg as text
                    set msgSubject to subject of msg
                    set msgSender to sender of msg
                    set msgDate to date received of msg as text
                    set msgRead to read status of msg

                    set msgData to msgId & "|" & msgSubject & "|" & msgSender & "|" & msgDate & "|" & msgRead
                    set end of resultList to msgData
                end try
            end repeat

            -- Join with newlines
            set AppleScript's text item delimiters to linefeed
            set output to resultList as text
            set AppleScript's text item delimiters to ""

            return output
        end tell
        """

        result = self._run_applescript(script)

        # Parse results
        messages = []
        if result:
            for line in result.split("\n"):
                if not line:
                    continue
                parts = line.split("|")
                if len(parts) >= 5:
                    messages.append({
                        "id": parts[0],
                        "subject": parts[1],
                        "sender": parts[2],
                        "date_received": parts[3],
                        "read_status": parts[4].lower() == "true",
                    })

        return messages

    def get_message(self, message_id: str, include_content: bool = True) -> dict[str, Any]:
        """
        Get full message details.

        Args:
            message_id: Message ID
            include_content: Include message body

        Returns:
            Message dictionary

        Raises:
            MailMessageNotFoundError: If message doesn't exist
        """
        message_id_safe = escape_applescript_string(sanitize_input(message_id))

        # Note: Direct message ID lookup is tricky in AppleScript
        # We need to search through mailboxes
        # For now, we'll use a simplified approach

        content_clause = 'set msgContent to content of msg' if include_content else 'set msgContent to ""'

        script = f"""
        tell application "Mail"
            -- Search all accounts for message
            repeat with acc in accounts
                repeat with mb in mailboxes of acc
                    try
                        set msg to first message of mb whose id is {message_id_safe}

                        set msgId to id of msg as text
                        set msgSubject to subject of msg
                        set msgSender to sender of msg
                        set msgDate to date received of msg as text
                        set msgRead to read status of msg
                        set msgFlagged to flagged status of msg
                        {content_clause}

                        return msgId & "|" & msgSubject & "|" & msgSender & "|" & msgDate & "|" & msgRead & "|" & msgFlagged & "|" & msgContent
                    end try
                end repeat
            end repeat

            error "Message not found"
        end tell
        """

        result = self._run_applescript(script)

        # Parse result
        parts = result.split("|", 6)  # Max 7 parts
        if len(parts) >= 6:
            return {
                "id": parts[0],
                "subject": parts[1],
                "sender": parts[2],
                "date_received": parts[3],
                "read_status": parts[4].lower() == "true",
                "flagged": parts[5].lower() == "true",
                "content": parts[6] if len(parts) > 6 else "",
            }

        raise MailMessageNotFoundError(f"Could not parse message: {message_id}")

    def get_attachments(self, message_id: str) -> list[dict[str, Any]]:
        """
        Get list of attachments from a message.

        Args:
            message_id: Message ID

        Returns:
            List of attachment dictionaries with name, mime_type, size, downloaded

        Raises:
            MailMessageNotFoundError: If message doesn't exist
        """
        message_id_safe = escape_applescript_string(sanitize_input(message_id))

        script = f"""
        tell application "Mail"
            -- Search all accounts for message
            repeat with acc in accounts
                repeat with mb in mailboxes of acc
                    try
                        set msg to first message of mb whose id is {message_id_safe}
                        set attList to mail attachments of msg

                        set resultList to {{}}
                        repeat with att in attList
                            set attName to name of att
                            set attType to MIME type of att
                            set attSize to file size of att
                            set attDownloaded to downloaded of att

                            set attData to attName & "|" & attType & "|" & attSize & "|" & attDownloaded
                            set end of resultList to attData
                        end repeat

                        -- Join with newlines
                        set AppleScript's text item delimiters to linefeed
                        set output to resultList as text
                        set AppleScript's text item delimiters to ""

                        return output
                    end try
                end repeat
            end repeat

            error "Message not found"
        end tell
        """

        result = self._run_applescript(script)

        # Parse results
        attachments = []
        if result:
            for line in result.split("\n"):
                if not line:
                    continue
                parts = line.split("|")
                if len(parts) >= 4:
                    attachments.append({
                        "name": parts[0],
                        "mime_type": parts[1],
                        "size": int(parts[2]) if parts[2].isdigit() else 0,
                        "downloaded": parts[3].lower() == "true",
                    })

        return attachments

    def delete_messages(
        self,
        message_ids: list[str],
        permanent: bool = False,
        skip_bulk_check: bool = True,
    ) -> int:
        """
        Delete messages (move to trash or permanent delete).

        Args:
            message_ids: List of message IDs to delete
            permanent: If True, permanently delete (bypass trash)
            skip_bulk_check: If False, enforce bulk operation limits

        Returns:
            Number of messages deleted

        Raises:
            ValueError: If bulk check fails
        """
        if not message_ids:
            return 0

        # Safety check for bulk operations
        if not skip_bulk_check and len(message_ids) > 100:
            raise ValueError(
                f"Too many messages for bulk delete ({len(message_ids)}). "
                "Maximum is 100 without skip_bulk_check=True"
            )

        id_list = ", ".join(message_ids)

        if permanent:
            # Permanent delete (not recommended, requires extra caution)
            script = f"""
            tell application "Mail"
                set idList to {{{id_list}}}
                set deleteCount to 0

                repeat with msgId in idList
                    repeat with acc in accounts
                        repeat with mb in mailboxes of acc
                            try
                                set msg to first message of mb whose id is msgId
                                delete msg
                                set deleteCount to deleteCount + 1
                            end try
                        end repeat
                    end repeat
                end repeat

                return deleteCount
            end tell
            """
        else:
            # Move to trash (standard delete)
            script = f"""
            tell application "Mail"
                set idList to {{{id_list}}}
                set deleteCount to 0

                repeat with msgId in idList
                    repeat with acc in accounts
                        repeat with mb in mailboxes of acc
                            try
                                set msg to first message of mb whose id is msgId
                                delete msg
                                set deleteCount to deleteCount + 1
                            end try
                        end repeat
                    end repeat
                end repeat

                return deleteCount
            end tell
            """

        result = self._run_applescript(script)
        return int(result) if result.isdigit() else 0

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
            to: List of To recipients (optional for drafts)
            cc: List of CC recipients
            bcc: List of BCC recipients
            visible: If True, open a compose window (default: False, stays in background)

        Returns:
            Draft message ID

        Raises:
            MailAppleScriptError: If draft creation fails
        """
        subject_safe = escape_applescript_string(sanitize_input(subject))
        body_safe = escape_applescript_string(sanitize_input(body))

        # Build recipient lists
        to_list = ", ".join(f'"{escape_applescript_string(addr)}"' for addr in (to or []))
        cc_list = ", ".join(f'"{escape_applescript_string(addr)}"' for addr in (cc or []))
        bcc_list = ", ".join(f'"{escape_applescript_string(addr)}"' for addr in (bcc or []))

        script = f"""
        tell application "Mail"
            set theMessage to make new outgoing message with properties {{subject:"{subject_safe}", content:"{body_safe}", visible:{str(visible).lower()}}}

            tell theMessage
                -- Add To recipients
                repeat with addr in {{{to_list}}}
                    make new to recipient with properties {{address:addr}}
                end repeat

                -- Add CC recipients
                repeat with addr in {{{cc_list}}}
                    make new cc recipient with properties {{address:addr}}
                end repeat

                -- Add BCC recipients
                repeat with addr in {{{bcc_list}}}
                    make new bcc recipient with properties {{address:addr}}
                end repeat
            end tell

            -- Return the message ID
            return id of theMessage as text
        end tell
        """

        result = self._run_applescript(script)
        return result

    def create_reply_draft(
        self,
        message_id: str,
        body: str,
        reply_all: bool = False,
        visible: bool = False,
    ) -> str:
        """
        Create a reply draft to an existing message.

        Args:
            message_id: ID of message to reply to
            body: Reply body text
            reply_all: If True, reply to all recipients
            visible: Requested window behaviour. NOTE: Mail ignores the
                `opening window` parameter on `reply` and always shows a
                compose window, so False is not currently honoured here.

        Returns:
            Draft message ID

        Raises:
            MailMessageNotFoundError: If original message doesn't exist
        """
        body_safe = escape_applescript_string(sanitize_input(body))
        reply_type = "reply to all" if reply_all else "reply"
        window_clause = "with opening window" if visible else "without opening window"

        script = f"""
        tell application "Mail"
            repeat with acc in accounts
                repeat with mb in mailboxes of acc
                    try
                        set origMsg to first message of mb whose id is "{message_id}"

                        -- Create reply message
                        set replyMsg to {reply_type} origMsg {window_clause}

                        -- Set body content
                        set content of replyMsg to "{body_safe}"

                        -- Return the message ID
                        return id of replyMsg as text
                    end try
                end repeat
            end repeat

            error "Message not found"
        end tell
        """

        result = self._run_applescript(script)
        return result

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
        script = f"""
        tell application "Mail"
            set outgoingMessages to outgoing messages
            repeat with msg in outgoingMessages
                if (id of msg as text) is "{draft_id}" then
                    send msg
                    return "sent"
                end if
            end repeat
            error "Draft not found"
        end tell
        """

        result = self._run_applescript(script)
        return result == "sent"

    def create_forward_draft(
        self,
        message_id: str,
        to: list[str],
        body: str = "",
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        visible: bool = False,
    ) -> str:
        """
        Create a forward draft to recipients.

        Args:
            message_id: ID of message to forward
            to: List of recipient email addresses
            body: Optional body text to add before forwarded content
            cc: Optional CC recipients
            bcc: Optional BCC recipients
            visible: Requested window behaviour. NOTE: Mail ignores the
                `opening window` parameter on `forward` and always shows a
                compose window, so False is not currently honoured here.

        Returns:
            Draft message ID

        Raises:
            ValueError: If no recipients provided
            MailMessageNotFoundError: If original message doesn't exist
        """
        from .utils import format_applescript_list, validate_email

        if not to:
            raise ValueError("At least one recipient required")

        # Validate all email addresses
        for email in to:
            if not validate_email(email):
                raise ValueError(f"Invalid email address: {email}")

        if cc:
            for email in cc:
                if not validate_email(email):
                    raise ValueError(f"Invalid CC email address: {email}")

        if bcc:
            for email in bcc:
                if not validate_email(email):
                    raise ValueError(f"Invalid BCC email address: {email}")

        body_safe = escape_applescript_string(sanitize_input(body))
        window_clause = "with opening window" if visible else "without opening window"
        to_list = format_applescript_list(to)
        cc_list = format_applescript_list(cc) if cc else '""'
        bcc_list = format_applescript_list(bcc) if bcc else '""'

        script = f"""
        tell application "Mail"
            repeat with acc in accounts
                repeat with mb in mailboxes of acc
                    try
                        set origMsg to first message of mb whose id is "{message_id}"

                        -- Create forward message
                        set fwdMsg to forward origMsg {window_clause}

                        -- Add body text before forwarded content
                        if "{body_safe}" is not "" then
                            set origContent to content of fwdMsg
                            set content of fwdMsg to "{body_safe}" & return & return & origContent
                        end if

                        -- Set recipients
                        set toRecipients to {to_list}
                        repeat with recipientAddr in toRecipients
                            make new to recipient at end of to recipients of fwdMsg with properties {{address:recipientAddr}}
                        end repeat

                        -- Set CC if provided
                        if {cc_list} is not "" then
                            set ccRecipients to {cc_list}
                            repeat with recipientAddr in ccRecipients
                                make new cc recipient at end of cc recipients of fwdMsg with properties {{address:recipientAddr}}
                            end repeat
                        end if

                        -- Set BCC if provided
                        if {bcc_list} is not "" then
                            set bccRecipients to {bcc_list}
                            repeat with recipientAddr in bccRecipients
                                make new bcc recipient at end of bcc recipients of fwdMsg with properties {{address:recipientAddr}}
                            end repeat
                        end if

                        -- Return the message ID
                        return id of fwdMsg as text
                    end try
                end repeat
            end repeat

            error "Message not found"
        end tell
        """

        result = self._run_applescript(script)
        return result
