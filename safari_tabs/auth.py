"""Get a working Anthropic client before any real work starts."""

import shutil
import subprocess
import sys
from collections.abc import Callable

import anthropic

SIGN_IN_HELP = (
    "Error: No valid Anthropic credentials.\n"
    "Run `ant auth login` (sign-ins expire; run it again if this worked before),\n"
    "or set ANTHROPIC_API_KEY as an environment variable."
)


class NotSignedInError(SystemExit):
    """
    No usable Anthropic credentials, and none could be obtained.

    As a SystemExit, it ends the program with its message (no traceback)
    and exit code 1 unless someone catches it.
    """


def connect_to_claude(
    ask: Callable[[str], str] = input,
    interactive: bool | None = None,
) -> anthropic.Anthropic:
    """
    Return a client whose credentials the API has just accepted.

    Credentials come from ANTHROPIC_API_KEY or the `ant auth login` sign-in.
    If they are missing or expired and we're in a terminal, offer to run
    `ant auth login`, then check again. Raises NotSignedInError otherwise.
    """
    try:
        return _verified_client()
    except (anthropic.CredentialsError, anthropic.AuthenticationError):
        pass

    if interactive is None:
        interactive = sys.stdin.isatty()
    if not (interactive and shutil.which("ant")):
        raise NotSignedInError(SIGN_IN_HELP)

    answer = ask("You're not signed in to Anthropic. Run `ant auth login` now? [Y/n] ")
    if answer.strip().lower() not in ("", "y", "yes"):
        raise NotSignedInError(SIGN_IN_HELP)

    subprocess.run(["ant", "auth", "login"], check=False)
    try:
        return _verified_client()
    except (anthropic.CredentialsError, anthropic.AuthenticationError):
        raise NotSignedInError(SIGN_IN_HELP) from None


def _verified_client() -> anthropic.Anthropic:
    """Build a client and prove its credentials with a free request."""
    client = anthropic.Anthropic()
    client.models.list(limit=1)
    return client
