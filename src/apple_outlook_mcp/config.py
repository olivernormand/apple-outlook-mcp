"""
Runtime configuration loaded from the environment.

Values come from the process environment, with a `.env` file used as a fallback
so the account name never has to be committed to the repository.
"""

import os

from dotenv import load_dotenv

from .exceptions import MailAccountNotConfiguredError

# Real environment variables win over the .env file, so a deployment can
# override whatever a developer has in their local file.
load_dotenv(override=False)

DEFAULT_ACCOUNT_NAME: str | None = os.environ.get("DEFAULT_ACCOUNT_NAME") or None


def resolve_account(account: str | None = None) -> str:
    """
    Resolve which account an operation should run against.

    Args:
        account: Explicit account name, or None to use the configured default

    Returns:
        The account name to use

    Raises:
        MailAccountNotConfiguredError: If no account was given and no default is set
    """
    resolved = account or DEFAULT_ACCOUNT_NAME

    if not resolved:
        raise MailAccountNotConfiguredError(
            "No account specified and DEFAULT_ACCOUNT_NAME is not set. "
            "Pass an explicit account name, or set DEFAULT_ACCOUNT_NAME in "
            "your .env file (see .env.example)."
        )

    return resolved
