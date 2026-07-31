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

mcp = FastMCP("Apple Outlook")

_mail: AppleMailConnector | None = None

# Errors that are reported back to the caller as text rather than raised.
MAIL_ERRORS = (
    MailAccountNotConfiguredError,
    MailAccountNotFoundError,
    MailMailboxNotFoundError,
    MailMessageNotFoundError,
    MailAppleScriptError,
    ValueError,
)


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
def list_accounts() -> str:
    """List all configured mail accounts.

    Use this to discover valid account names, including the one to set as
    DEFAULT_ACCOUNT_NAME.

    Returns:
        Formatted list of accounts and their email addresses
    """
    try:
        accounts = get_mail().list_accounts()

        if not accounts:
            return "No accounts found."

        lines = [f"Found {len(accounts)} account(s):\n"]
        for acc in accounts:
            addresses = ", ".join(acc["email_addresses"]) or "no addresses"
            lines.append(f"  {acc['name']} ({addresses})")

        return "\n".join(lines)

    except MAIL_ERRORS as e:
        return f"Error: {e}"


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
        mailboxes = get_mail().list_mailboxes(account)

        if not mailboxes:
            return f"No mailboxes found for account '{account}'."

        lines = [f"Mailboxes for '{account}':\n"]
        for mb in mailboxes:
            unread = f" ({mb['unread_count']} unread)" if mb["unread_count"] else ""
            lines.append(f"  {mb['name']}{unread}")

        return "\n".join(lines)

    except MAIL_ERRORS as e:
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

    Message IDs returned here are Apple Mail's volatile integer IDs. They can
    change when mail syncs, so use them promptly and re-run the search rather
    than storing them.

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
        messages = get_mail().search_messages(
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
            read_marker = "" if msg["read_status"] else " [UNREAD]"
            lines.append(f"{i}. {msg['subject'] or 'No subject'}{read_marker}")
            lines.append(f"   From: {msg['sender']}")
            lines.append(f"   Date: {msg['date_received']}")
            lines.append(f"   ID: {msg['id']} (in {account}/{mailbox})\n")

        return "\n".join(lines)

    except MAIL_ERRORS as e:
        return f"Error: {e}"


@mcp.tool
def get_message(
    message_id: str,
    include_content: bool = True,
    account: str | None = None,
    mailbox: str | None = None,
) -> str:
    """Get full details of a specific message.

    Args:
        message_id: Message ID from search results
        include_content: Include message body (default: true)
        account: Account containing the message. Omit to use the default account.
        mailbox: Mailbox containing the message. Passing both this and account
            makes the lookup direct instead of scanning every mailbox.

    Returns:
        Formatted message details
    """
    try:
        msg = get_mail().get_message(
            message_id,
            include_content=include_content,
            account=resolve_account(account),
            mailbox=mailbox,
        )

        lines = [
            f"Subject: {msg['subject'] or 'No subject'}",
            f"From: {msg['sender']}",
            f"Date: {msg['date_received']}",
            f"Read: {'Yes' if msg['read_status'] else 'No'}",
            f"Flagged: {'Yes' if msg['flagged'] else 'No'}",
            f"ID: {msg['id']}",
        ]

        if include_content and msg["content"]:
            lines.append(f"\n--- Content ---\n{msg['content']}")

        return "\n".join(lines)

    except MAIL_ERRORS as e:
        return f"Error: {e}"


@mcp.tool
def get_attachments(
    message_id: str,
    account: str | None = None,
    mailbox: str | None = None,
) -> str:
    """Get list of attachments from a message.

    Args:
        message_id: Message ID from search results
        account: Account containing the message. Omit to use the default account.
        mailbox: Mailbox containing the message. Passing both this and account
            makes the lookup direct instead of scanning every mailbox.

    Returns:
        Formatted list of attachments
    """
    try:
        attachments = get_mail().get_attachments(
            message_id,
            account=resolve_account(account),
            mailbox=mailbox,
        )

        if not attachments:
            return "No attachments found."

        lines = [f"Found {len(attachments)} attachment(s):\n"]
        for i, att in enumerate(attachments, 1):
            size_kb = att["size"] / 1024
            downloaded = "Downloaded" if att["downloaded"] else "Not downloaded"
            lines.append(f"{i}. {att['name']}")
            lines.append(f"   Type: {att['mime_type']}")
            lines.append(f"   Size: {size_kb:.1f} KB ({downloaded})\n")

        return "\n".join(lines)

    except MAIL_ERRORS as e:
        return f"Error: {e}"


# =============================================================================
# Delete Tools
# =============================================================================


@mcp.tool
def delete_messages(
    message_ids: list[str],
    permanent: bool = False,
    account: str | None = None,
) -> str:
    """Delete messages, moving them to Deleted Items.

    Message IDs are volatile and can change when mail syncs. Re-run a search
    immediately before deleting so an ID cannot resolve to a different message.

    Args:
        message_ids: List of message IDs to delete
        permanent: If True, also purge each message from Deleted Items
        account: Account containing the messages. Omit to use the default account.

    Returns:
        Result message reporting what was trashed and what was purged
    """
    try:
        if not message_ids:
            return "No messages to delete."

        if len(message_ids) > 100:
            return f"Error: Cannot delete {len(message_ids)} messages at once (max: 100)."

        counts = get_mail().delete_messages(
            message_ids=message_ids,
            permanent=permanent,
            account=resolve_account(account),
        )

        if not permanent:
            return f"Moved {counts['trashed']} message(s) to Deleted Items."

        # Report the two steps separately: purging can fail independently of
        # the move, and claiming a permanent delete that did not happen would
        # be worse than reporting the shortfall.
        summary = (
            f"Moved {counts['trashed']} message(s) to Deleted Items, "
            f"of which {counts['purged']} were purged permanently."
        )
        remaining = counts["trashed"] - counts["purged"]
        if remaining > 0:
            summary += f" {remaining} could not be purged and remain in Deleted Items."

        return summary

    except MAIL_ERRORS as e:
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
        to: List of recipient email addresses
        cc: List of CC recipients
        bcc: List of BCC recipients
        visible: Open a compose window for review (default: False)

    Returns:
        Success message with draft ID
    """
    try:
        draft_id = get_mail().create_draft(
            subject=subject,
            body=body,
            to=to,
            cc=cc,
            bcc=bcc,
            visible=visible,
        )

        recipients = ", ".join(to) if to else "No recipients"
        return f"Draft created. ID: {draft_id}\nTo: {recipients}\nSubject: {subject}"

    except MAIL_ERRORS as e:
        return f"Error creating draft: {e}"


@mcp.tool
def create_reply_draft(
    message_id: str,
    body: str,
    reply_all: bool = False,
    account: str | None = None,
    mailbox: str | None = None,
) -> str:
    """Create a reply draft to an existing message (does not send).

    Mail always opens a compose window for replies; this cannot be suppressed.

    Args:
        message_id: ID of the message to reply to
        body: Reply body text
        reply_all: If True, reply to all recipients (default: False)
        account: Account containing the message. Omit to use the default account.
        mailbox: Mailbox containing the message, for a direct lookup.

    Returns:
        Success message with draft ID
    """
    try:
        draft_id = get_mail().create_reply_draft(
            message_id=message_id,
            body=body,
            reply_all=reply_all,
            account=resolve_account(account),
            mailbox=mailbox,
        )

        reply_type = "Reply-all" if reply_all else "Reply"
        return f"{reply_type} draft created. ID: {draft_id}\nOriginal message: {message_id}"

    except MAIL_ERRORS as e:
        return f"Error creating reply: {e}"


@mcp.tool
def create_forward_draft(
    message_id: str,
    to: list[str],
    body: str = "",
    cc: list[str] | None = None,
    bcc: list[str] | None = None,
    account: str | None = None,
    mailbox: str | None = None,
) -> str:
    """Create a forward draft (does not send).

    Original message content and attachments are automatically included.
    Mail always opens a compose window for forwards; this cannot be suppressed.

    Args:
        message_id: ID of the message to forward
        to: List of recipient email addresses
        body: Optional body text to add before forwarded content
        cc: Optional CC recipients
        bcc: Optional BCC recipients
        account: Account containing the message. Omit to use the default account.
        mailbox: Mailbox containing the message, for a direct lookup.

    Returns:
        Success message with draft ID
    """
    try:
        draft_id = get_mail().create_forward_draft(
            message_id=message_id,
            to=to,
            body=body,
            cc=cc,
            bcc=bcc,
            account=resolve_account(account),
            mailbox=mailbox,
        )

        return (
            f"Forward draft created. ID: {draft_id}\n"
            f"To: {', '.join(to)}\nOriginal message: {message_id}"
        )

    except MAIL_ERRORS as e:
        return f"Error creating forward: {e}"


@mcp.tool
def send_draft(draft_id: str) -> str:
    """Send an existing draft by its ID.

    Draft IDs are Mail's volatile outgoing-message indices and are reused as
    drafts open and close. Send immediately after creating the draft; an ID
    held across other draft operations may resolve to a different message.

    Args:
        draft_id: ID of the draft to send

    Returns:
        Success or error message
    """
    try:
        if get_mail().send_draft(draft_id):
            return f"Draft {draft_id} sent successfully."
        return f"Failed to send draft {draft_id}."

    except MAIL_ERRORS as e:
        return f"Error sending draft: {e}"


# =============================================================================
# Entry Point
# =============================================================================


def main():
    """Run the MCP server."""
    mcp.run()


if __name__ == "__main__":
    main()
