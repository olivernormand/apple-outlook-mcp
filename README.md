# Apple Outlook MCP Server

An MCP server for managing Exchange/Outlook accounts in Apple Mail on macOS.

## Features

- **Read emails** - Search, view messages, and list attachments
- **Draft workflow** - Create drafts, replies, forwards, then send when ready
- **Delete emails** - Move messages to Deleted Items
- **Local-first** - Uses Apple Mail's existing authentication, no OAuth setup required

## Setup

### Prerequisites

- Apple Mail configured with an Exchange/Outlook account
- macOS (uses AppleScript to control Mail.app)

### Configuration

Copy `.env.example` to `.env` and set your default account:

```bash
cp .env.example .env
```

```
DEFAULT_ACCOUNT_NAME=Home
```

`DEFAULT_ACCOUNT_NAME` is the account name as it appears in Mail.app. Tools that
take an `account` argument use it when the argument is omitted, so you rarely
need to pass one explicitly. `.env` is gitignored — the account name is never
committed. Real environment variables take precedence over the file, so you can
override it per-deployment.

If no account is passed and `DEFAULT_ACCOUNT_NAME` is unset, tools fail with an
explicit error rather than guessing.

### Configure Claude Desktop

Add this to your Claude Desktop config (`~/Library/Application Support/Claude/claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "apple-outlook": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/olivernormand/apple-outlook-mcp", "apple-outlook-mcp"]
    }
  }
}
```

## Available Tools

### Read

| Tool | Description |
|------|-------------|
| `list_mailboxes` | List mailboxes for an account |
| `search_messages` | Search with filters (sender, subject, read status) |
| `get_message` | Get full message details and content |
| `get_attachments` | List attachments on a message |

### Draft

| Tool | Description |
|------|-------------|
| `create_draft` | Create a new email draft |
| `create_reply_draft` | Create a reply to a message |
| `create_forward_draft` | Create a forward of a message |
| `send_draft` | Send a draft by ID |

### Delete

| Tool | Description |
|------|-------------|
| `delete_messages` | Move messages to Deleted Items |

## Architecture

- **Local-first**: All operations run locally via AppleScript
- **No OAuth**: Uses Apple Mail's existing account authentication
- **Draft workflow**: Drafts are created without sending. `create_draft` composes in
  the background by default; pass `visible=true` to open a compose window instead.
  Replies and forwards always open a window — Mail ignores the `opening window`
  parameter on its `reply` and `forward` commands, so `visible=false` has no
  effect there.
- **Exchange-optimized**: Uses Exchange mailbox naming (Inbox, Sent Items, Deleted Items)

The server communicates with Mail.app via AppleScript (`osascript`). Your credentials stay in Apple Mail - this server never handles authentication directly.

## Local Development

```bash
git clone https://github.com/onormand/apple-outlook-mcp
cd apple-outlook-mcp
uv sync

uv run apple-outlook-mcp
```

## Acknowledgments

This project evolved from [apple-mail-mcp](https://github.com/s-morgan-jeffries/apple-mail-mcp) by Scott Morgan-Jeffries.

## License

MIT
