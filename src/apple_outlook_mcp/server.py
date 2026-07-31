"""Apple Outlook MCP Server using FastMCP."""

from fastmcp import FastMCP

from .config import resolve_account
from .exceptions import (
    MailAccountNotConfiguredError,
    MailAccountNotFoundError,
    MailAppleScriptError,
    MailMailboxNotFoundError,
    MailMessageNotFoundError,
)
from .mail_connector import AppleMailConnector

# Initialize FastMCP server
mcp = FastMCP("Apple Outlook")

# Lazy initialization for mail connector
_mail: AppleMailConnector | None = None


def get_mail() -> AppleMailConnector:
    """Get or initialize the mail connector."""
    global _mail
    if _mail is None:
        _mail = AppleMailConnector()
    return _mail


# =============================================================================
# Read Tools
# =============================================================================


@mcp.tool
def list_mailboxes(account: str | None = None) -> str:
    """List all mailboxes for an account.

    Args:
        account: Account name. Omit to use the configured default account.

    Returns:
        Formatted list of mailboxes with unread counts
    """
    try:
        account = resolve_account(account)
        mail = get_mail()
        mailboxes = mail.list_mailboxes(account)

        if not mailboxes:
            return f"No mailboxes found for account '{account}'."

        # Parse the raw mailbox data
        raw = mailboxes[0].get("raw", "")
        if not raw:
            return f"No mailboxes found for account '{account}'."

        lines = [f"Mailboxes for '{account}':\n"]
        # Parse "mbName:X, unreadCount:Y" format
        parts = raw.split(", mbName:")
        for part in parts:
            part = part.replace("mbName:", "")
            if ", unreadCount:" in part:
                name, count = part.split(", unreadCount:")
                unread = f" ({count} unread)" if count != "0" else ""
                lines.append(f"  {name}{unread}")

        return "\n".join(lines)

    except MailAccountNotConfiguredError as e:
        return f"Error: {e}"
    except MailAccountNotFoundError:
        return f"Error: Account '{account}' not found."
    except MailAppleScriptError as e:
        return f"Error: {e}"


@mcp.tool
def search_messages(
    account: str | None = None,
    mailbox: str = "Inbox",
    sender_contains: str | None = None,
    subject_contains: str | None = None,
    read_status: bool | None = None,
    limit: int = 20,
) -> str:
    """Search for messages matching criteria.

    Args:
        account: Account name. Omit to use the configured default account.
        mailbox: Mailbox name (default: "Inbox")
        sender_contains: Filter by sender email/name
        subject_contains: Filter by subject keywords
        read_status: Filter by read status (true=read, false=unread)
        limit: Maximum results (default: 20)

    Returns:
        Formatted list of matching messages
    """
    try:
        account = resolve_account(account)
        mail = get_mail()
        messages = mail.search_messages(
            account=account,
            mailbox=mailbox,
            sender_contains=sender_contains,
            subject_contains=subject_contains,
            read_status=read_status,
            limit=limit,
        )

        if not messages:
            return f"No messages found in {account}/{mailbox}."

        lines = [f"Found {len(messages)} messages in {account}/{mailbox}:\n"]

        for i, msg in enumerate(messages, 1):
            read_marker = "" if msg.get("read_status") else " [UNREAD]"
            lines.append(f"{i}. {msg.get('subject', 'No subject')}{read_marker}")
            lines.append(f"   From: {msg.get('sender', 'Unknown')}")
            lines.append(f"   Date: {msg.get('date_received', 'Unknown')}")
            lines.append(f"   ID: {msg.get('id', 'Unknown')}\n")

        return "\n".join(lines)

    except MailAccountNotConfiguredError as e:
        return f"Error: {e}"
    except (MailAccountNotFoundError, MailMailboxNotFoundError) as e:
        return f"Error: {e}"
    except MailAppleScriptError as e:
        return f"Error: {e}"


@mcp.tool
def get_message(message_id: str, include_content: bool = True) -> str:
    """Get full details of a specific message.

    Args:
        message_id: Message ID from search results
        include_content: Include message body (default: true)

    Returns:
        Formatted message details
    """
    try:
        mail = get_mail()
        msg = mail.get_message(message_id, include_content=include_content)

        lines = [
            f"Subject: {msg.get('subject', 'No subject')}",
            f"From: {msg.get('sender', 'Unknown')}",
            f"Date: {msg.get('date_received', 'Unknown')}",
            f"Read: {'Yes' if msg.get('read_status') else 'No'}",
            f"Flagged: {'Yes' if msg.get('flagged') else 'No'}",
            f"ID: {msg.get('id', message_id)}",
        ]

        if include_content and msg.get("content"):
            lines.append(f"\n--- Content ---\n{msg.get('content')}")

        return "\n".join(lines)

    except MailMessageNotFoundError:
        return f"Error: Message '{message_id}' not found."
    except MailAppleScriptError as e:
        return f"Error: {e}"


@mcp.tool
def get_attachments(message_id: str) -> str:
    """Get list of attachments from a message.

    Args:
        message_id: Message ID from search results

    Returns:
        Formatted list of attachments
    """
    try:
        mail = get_mail()
        attachments = mail.get_attachments(message_id)

        if not attachments:
            return "No attachments found."

        lines = [f"Found {len(attachments)} attachment(s):\n"]

        for i, att in enumerate(attachments, 1):
            size_kb = att.get("size", 0) / 1024
            downloaded = "Downloaded" if att.get("downloaded") else "Not downloaded"
            lines.append(f"{i}. {att.get('name', 'Unknown')}")
            lines.append(f"   Type: {att.get('mime_type', 'Unknown')}")
            lines.append(f"   Size: {size_kb:.1f} KB ({downloaded})\n")

        return "\n".join(lines)

    except MailMessageNotFoundError:
        return f"Error: Message '{message_id}' not found."
    except MailAppleScriptError as e:
        return f"Error: {e}"


# =============================================================================
# Delete Tools
# =============================================================================


@mcp.tool
def delete_messages(message_ids: list[str], permanent: bool = False) -> str:
    """Delete messages (move to trash or permanently delete).

    Args:
        message_ids: List of message IDs to delete
        permanent: If True, permanently delete; if False, move to Deleted Items (default)

    Returns:
        Result message
    """
    try:
        if not message_ids:
            return "No messages to delete."

        if len(message_ids) > 100:
            return (
                f"Error: Cannot delete {len(message_ids)} messages at once (max: 100)."
            )

        mail = get_mail()
        count = mail.delete_messages(
            message_ids=message_ids,
            permanent=permanent,
            skip_bulk_check=False,
        )

        action = "permanently deleted" if permanent else "moved to Deleted Items"
        return f"Successfully {action} {count} message(s)."

    except MailMessageNotFoundError as e:
        return f"Error: {e}"
    except MailAppleScriptError as e:
        return f"Error: {e}"


# =============================================================================
# Draft Tools
# =============================================================================


@mcp.tool
def create_draft(
    subject: str,
    body: str,
    to: list[str] | None = None,
    cc: list[str] | None = None,
    bcc: list[str] | None = None,
    visible: bool = False,
) -> str:
    """Create a new email draft (does not send).

    Args:
        subject: Email subject
        body: Email body (plain text)
        to: List of recipient email addresses (optional)
        cc: List of CC recipients (optional)
        bcc: List of BCC recipients (optional)
        visible: Open a compose window for review (default: False)

    Returns:
        Success message with draft ID
    """
    try:
        mail = get_mail()
        draft_id = mail.create_draft(
            subject=subject,
            body=body,
            to=to,
            cc=cc,
            bcc=bcc,
            visible=visible,
        )

        recipients = ", ".join(to) if to else "No recipients"
        return f"Draft created. ID: {draft_id}\nTo: {recipients}\nSubject: {subject}"

    except MailAppleScriptError as e:
        return f"Error creating draft: {e}"


@mcp.tool
def create_reply_draft(
    message_id: str,
    body: str,
    reply_all: bool = False,
    visible: bool = False,
) -> str:
    """Create a reply draft to an existing message (does not send).

    Args:
        message_id: ID of the message to reply to
        body: Reply body text
        reply_all: If True, reply to all recipients (default: False)
        visible: Requested window behaviour. Mail always opens a compose window
            for replies regardless of this value.

    Returns:
        Success message with draft ID
    """
    try:
        mail = get_mail()
        draft_id = mail.create_reply_draft(
            message_id=message_id,
            body=body,
            reply_all=reply_all,
            visible=visible,
        )

        reply_type = "Reply-all" if reply_all else "Reply"
        return f"{reply_type} draft created. ID: {draft_id}\nOriginal message: {message_id}"

    except MailMessageNotFoundError:
        return f"Error: Message '{message_id}' not found."
    except MailAppleScriptError as e:
        return f"Error creating reply: {e}"


@mcp.tool
def create_forward_draft(
    message_id: str,
    to: list[str],
    body: str = "",
    cc: list[str] | None = None,
    bcc: list[str] | None = None,
    visible: bool = False,
) -> str:
    """Create a forward draft (does not send).

    Original message content and attachments are automatically included.

    Args:
        message_id: ID of the message to forward
        to: List of recipient email addresses
        body: Optional body text to add before forwarded content
        cc: Optional CC recipients
        bcc: Optional BCC recipients
        visible: Requested window behaviour. Mail always opens a compose window
            for forwards regardless of this value.

    Returns:
        Success message with draft ID
    """
    try:
        if not to:
            return "Error: At least one recipient required."

        mail = get_mail()
        draft_id = mail.create_forward_draft(
            message_id=message_id,
            to=to,
            body=body,
            cc=cc,
            bcc=bcc,
            visible=visible,
        )

        recipients = ", ".join(to)
        return f"Forward draft created. ID: {draft_id}\nTo: {recipients}\nOriginal message: {message_id}"

    except ValueError as e:
        return f"Error: {e}"
    except MailMessageNotFoundError:
        return f"Error: Message '{message_id}' not found."
    except MailAppleScriptError as e:
        return f"Error creating forward: {e}"


@mcp.tool
def send_draft(draft_id: str) -> str:
    """Send an existing draft by its ID.

    Use this after create_draft, create_reply_draft, or create_forward_draft.

    Args:
        draft_id: ID of the draft to send

    Returns:
        Success or error message
    """
    try:
        mail = get_mail()
        success = mail.send_draft(draft_id)

        if success:
            return f"Draft {draft_id} sent successfully."
        else:
            return f"Failed to send draft {draft_id}."

    except MailMessageNotFoundError:
        return f"Error: Draft '{draft_id}' not found."
    except MailAppleScriptError as e:
        return f"Error sending draft: {e}"


# =============================================================================
# Entry Point
# =============================================================================


def main():
    """Run the MCP server."""
    mcp.run()


if __name__ == "__main__":
    main()
