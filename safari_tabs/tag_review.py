"""Let the user talk to Claude about the proposed tags before anything is saved."""

import logging
import sys
from collections.abc import Callable

import anthropic

logger = logging.getLogger(__name__)

EXAMPLES_PER_TAG = 3
HELP = (
    "\nTell Claude what to change, for example: merge 2 and 5 into Recipes."
    "\nPress Enter without typing anything to save."
)


def review_tags(
    groups: dict[str, list[dict]],
    revise: Callable[[str], tuple[str, dict[str, list[dict]]]],
    ask: Callable[[str], str] = input,
    interactive: bool | None = None,
) -> dict[str, list[dict]]:
    """
    Show the proposed tags and pass the user's requests to `revise` until they
    press Enter. `revise` returns Claude's reply and the updated tags.

    Outside a terminal there is nobody to ask, so the tags are returned as they are.
    """
    if interactive is None:
        interactive = sys.stdin.isatty()
    if not interactive:
        return groups

    _show_tags(groups)
    logger.info(HELP)
    while request := ask("\nYou: ").strip():
        try:
            reply, groups = revise(request)
        except (anthropic.APIError, ValueError) as exc:  # ValueError: an answer that was cut off
            logger.warning(f"That didn't work, so nothing changed. Please try again. ({exc})")
            continue
        _show_tags(groups)
        logger.info(f"\nClaude: {reply}")
    return groups


def _show_tags(groups: dict[str, list[dict]]) -> None:
    logger.info("\nProposed tags:")
    for number, (name, tabs) in enumerate(groups.items(), start=1):
        examples = ", ".join(tab["title"][:40] for tab in tabs[:EXAMPLES_PER_TAG])
        logger.info(f"  {number}. {name} ({len(tabs)}): {examples}")
