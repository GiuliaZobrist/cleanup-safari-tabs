"""Group browser tabs into tags by asking Claude."""

import json
import logging
import re
from pathlib import Path
from urllib.parse import urlparse

import anthropic

logger = logging.getLogger(__name__)

SYSTEM_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "system_prompt_categorizer.txt"

DEFAULT_MODEL = "claude-sonnet-4-6"
MAX_RESPONSE_TOKENS = 8192

UNASSIGNED_TAG = "Other"  # tabs Claude left out of its answer
UNPARSEABLE_TAG = "Unsorted"  # every tab, when Claude's answer is not valid JSON


class TabCategorizer:
    """
    Sorts tabs into tags with a single Claude call.

    The API client is passed in rather than created here, so the caller decides
    how it is configured and tests can supply a fake one.

    validated_tags: names of existing tags that Claude should reuse exactly
                    when a tab fits one of them.
    """

    def __init__(
        self,
        client: anthropic.Anthropic,
        validated_tags: list[str] | None = None,
        model: str = DEFAULT_MODEL,
    ) -> None:
        self._client = client
        self._validated_tags = validated_tags or []
        self._model = model
        self._system_prompt = SYSTEM_PROMPT_PATH.read_text(encoding="utf-8").strip()

    def categorize(self, tabs: list[dict]) -> tuple[dict[str, list[dict]], anthropic.types.Usage]:
        """
        Return ({tag_name: [tab, ...]}, token usage).

        Each returned tab is a copy of the input tab with a 'tag' key added.
        Every input tab appears exactly once, even if Claude's answer is
        incomplete or unreadable.
        """
        response = self._ask_claude(self._build_user_message(tabs))
        answer = response.content[0].text

        try:
            tag_entries = self._parse_tag_entries(answer)
        except json.JSONDecodeError as exc:
            logger.warning(f"JSON parse failed: {exc}\nRaw response:\n{answer[:500]}")
            return {UNPARSEABLE_TAG: self._label(tabs, UNPARSEABLE_TAG)}, response.usage

        return self._group_tabs(tabs, tag_entries), response.usage

    # --- Asking Claude ---

    def _ask_claude(self, user_message: str) -> anthropic.types.Message:
        return self._client.messages.create(
            model=self._model,
            max_tokens=MAX_RESPONSE_TOKENS,
            system=[
                {
                    "type": "text",
                    "text": self._system_prompt,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[{"role": "user", "content": user_message}],
        )

    def _build_user_message(self, tabs: list[dict]) -> str:
        tab_lines = "\n".join(
            f"{index}. [{self._domain(tab['url'])}] {tab['title']} — {tab['url']}"
            for index, tab in enumerate(tabs)
        )

        validated_hint = ""
        if self._validated_tags:
            names = ", ".join(f'"{name}"' for name in self._validated_tags)
            validated_hint = (
                "\n\nIMPORTANT: The following tag names are already validated and stable. "
                f"If any tabs belong to one of these topics, use the EXACT same name: {names}."
            )

        return (
            f"Here are {len(tabs)} open browser tabs to tag:\n\n{tab_lines}"
            f"{validated_hint}\n\nAssign each tab index to a tag. Return only JSON."
        )

    @staticmethod
    def _domain(url: str) -> str:
        return (urlparse(url).hostname or "").removeprefix("www.")

    # --- Reading Claude's answer ---

    @staticmethod
    def _parse_tag_entries(answer: str) -> list[dict]:
        """Extract the tag list, ignoring any markdown fences or text around the JSON."""
        json_block = re.search(r"\{.*\}", answer, re.DOTALL)  # from the first { to the last }
        if json_block:
            answer = json_block.group()
        return json.loads(answer).get("tags", [])

    @classmethod
    def _group_tabs(cls, tabs: list[dict], tag_entries: list[dict]) -> dict[str, list[dict]]:
        """Turn Claude's tab indices back into tabs, skipping invalid or repeated indices."""
        groups: dict[str, list[dict]] = {}
        remaining = dict(enumerate(tabs))

        for entry in tag_entries:
            tag = entry.get("name", UNASSIGNED_TAG)
            chosen = [
                remaining.pop(index)
                for index in entry.get("tabs", [])
                if isinstance(index, int) and index in remaining
            ]
            if chosen:
                # Extend rather than assign: Claude may list the same tag twice.
                groups.setdefault(tag, []).extend(cls._label(chosen, tag))

        if remaining:
            leftovers = cls._label(list(remaining.values()), UNASSIGNED_TAG)
            groups.setdefault(UNASSIGNED_TAG, []).extend(leftovers)

        return groups

    @staticmethod
    def _label(tabs: list[dict], tag: str) -> list[dict]:
        return [{**tab, "tag": tag} for tab in tabs]
