"""Group browser tabs into tags by asking Claude."""

from pathlib import Path
from urllib.parse import urlparse

import anthropic
from pydantic import BaseModel

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
SYSTEM_PROMPT_PATH = PROMPTS_DIR / "system_prompt_categorizer.txt"
REVISION_PROMPT_PATH = PROMPTS_DIR / "revision_prompt.txt"

DEFAULT_MODEL = "claude-sonnet-4-6"
MAX_RESPONSE_TOKENS = 8192

UNASSIGNED_TAG = "Other"  # tabs Claude left out of its answer


class Tag(BaseModel):
    name: str
    tabs: list[int]  # positions in the list of tabs


class Answer(BaseModel):
    """What Claude sends back. The API makes it answer in exactly this shape."""

    reply: str
    tags: list[Tag]


class TabCategorizer:
    """
    A conversation with Claude about how to tag your tabs.

    categorize() starts it, and each revise() continues it, so Claude
    remembers the tabs and all earlier requests.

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
        self._revision_prompt = REVISION_PROMPT_PATH.read_text(encoding="utf-8").strip()

        self._tabs: list[dict] = []
        self._tags: list[Tag] = []
        self._messages: list[dict] = []

    def categorize(self, tabs: list[dict]) -> tuple[dict[str, list[dict]], anthropic.types.Usage]:
        """Return ({tag_name: [tab, ...]}, token usage). Every tab appears exactly once."""
        self._tabs = tabs
        self._messages = []
        response = self._send(self._describe_tabs())
        return self._tabs_by_tag(), response.usage

    def revise(self, request: str) -> tuple[str, dict[str, list[dict]]]:
        """Change the tags as the user asks. Return (Claude's reply, {tag_name: [tab, ...]})."""
        response = self._send(self._revision_prompt.format(tags=self._describe_tags(), request=request))
        return response.parsed_output.reply, self._tabs_by_tag()

    # --- Talking to Claude ---

    def _send(self, text: str) -> anthropic.types.ParsedMessage[Answer]:
        """Send the next message of the conversation and update the tags with Claude's answer."""
        question = {"role": "user", "content": text}
        response = self._client.messages.parse(
            model=self._model,
            max_tokens=MAX_RESPONSE_TOKENS,
            system=[{"type": "text", "text": self._system_prompt, "cache_control": {"type": "ephemeral"}}],
            messages=[*self._messages, question],
            output_format=Answer,
        )
        answer = response.parsed_output
        self._tags = self._clean_up(answer.tags)

        # Remember the cleaned-up tags, because those are the ones the user sees.
        shown = Answer(reply=answer.reply, tags=self._tags)
        self._messages += [question, {"role": "assistant", "content": shown.model_dump_json()}]
        return response

    def _describe_tabs(self) -> str:
        lines = [f"Here are {len(self._tabs)} open browser tabs to tag:\n"]
        for index, tab in enumerate(self._tabs):
            domain = (urlparse(tab["url"]).hostname or "").removeprefix("www.")
            lines.append(f"{index}. [{domain}] {tab['title']} — {tab['url']}")

        if self._validated_tags:
            names = ", ".join(f'"{name}"' for name in self._validated_tags)
            lines.append(
                "\nIMPORTANT: The following tag names are already validated and stable. "
                f"If any tabs belong to one of these topics, use the EXACT same name: {names}."
            )
        return "\n".join(lines)

    def _describe_tags(self) -> str:
        return "\n".join(f"{number}. {tag.name} (tabs {tag.tabs})" for number, tag in enumerate(self._tags, start=1))

    # --- Using Claude's answer ---

    def _clean_up(self, tags: list[Tag]) -> list[Tag]:
        """Make sure every tab is in exactly one tag, and every tag name appears once."""
        tabs_by_name: dict[str, list[int]] = {}
        remaining = list(range(len(self._tabs)))

        for tag in tags:
            for index in tag.tabs:
                if index in remaining:  # skips tabs that don't exist or already have a tag
                    remaining.remove(index)
                    tabs_by_name.setdefault(tag.name, []).append(index)

        if remaining:
            tabs_by_name.setdefault(UNASSIGNED_TAG, []).extend(remaining)
        return [Tag(name=name, tabs=indices) for name, indices in tabs_by_name.items()]

    def _tabs_by_tag(self) -> dict[str, list[dict]]:
        return {tag.name: [{**self._tabs[index], "tag": tag.name} for index in tag.tabs] for tag in self._tags}
