import argparse
import logging
import os
import sys
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from safari_tabs.auth import connect_to_claude
from safari_tabs.categorizer import TabCategorizer
from safari_tabs.extractor import get_safari_tabs
from safari_tabs.sanitizer import sanitize_tabs
from safari_tabs.tag_review import review_tags
from safari_tabs.vault_writer import get_validated_tag_names, write_vault

logger = logging.getLogger("safari_tabs")  # parent of every module's logger

DEFAULT_VAULT_PATH = Path.home() / "Documents" / "safari-tabs-vault"


def main() -> None:
    parser = argparse.ArgumentParser(prog="safari-tabs")
    parser.add_argument("--no-icloud", action="store_true", help="skip tabs from other devices (iCloud Tabs)")
    args = parser.parse_args()

    # Show our own progress messages, but only warnings from libraries.
    logging.basicConfig(format="%(message)s")
    logger.setLevel(logging.INFO)

    load_dotenv()

    vault_env = os.environ.get("SAFARI_TABS_VAULT")
    VAULT_PATH = Path(vault_env) if vault_env else DEFAULT_VAULT_PATH

    client = connect_to_claude()

    logger.info("Extracting Safari tabs...")
    try:
        tabs = get_safari_tabs(include_icloud=not args.no_icloud)
    except (RuntimeError, ValueError) as e:
        logger.error(f"Error: {e}")
        sys.exit(1)

    logger.info(f"Found {len(tabs)} tabs.")

    tabs, flagged = sanitize_tabs(tabs)
    if flagged:
        logger.warning(f"\nWARNING: {len(flagged)} tab(s) contained sensitive data in their URL — redacted before saving:")
        for item in flagged:
            logger.warning(f"  • {item['title']}")
            for reason in item["reasons"]:
                logger.warning(f"      – {reason}")
        logger.info("")

    validated_names = get_validated_tag_names(VAULT_PATH)
    if validated_names:
        logger.info(f"Stable tags (will be preserved): {', '.join(validated_names)}")

    logger.info("Categorizing with Claude...")
    categorizer = TabCategorizer(client, validated_tags=validated_names)
    clusters, usage = categorizer.categorize(tabs)
    clusters = review_tags(clusters, categorizer.revise)

    tag_summary = ", ".join(
        f"{name} ({len(t)})" for name, t in clusters.items()
    )
    logger.info(f"Tags: {tag_summary}")

    saved_date = date.today().isoformat()
    logger.info(f"Writing vault to {VAULT_PATH}/{saved_date}/...")
    write_vault(clusters, VAULT_PATH, saved_date)

    total = sum(len(t) for t in clusters.values())
    logger.info(f"\nDone. Saved {total} tabs across {len(clusters)} tags.")
    logger.info(f"Vault: {VAULT_PATH}")
    logger.info(f"Open 'Safari Tabs.md' or the {saved_date}/ folder in Obsidian to browse.")

    cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
    cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    billed_input = usage.input_tokens - cache_read
    logger.info(
        f"\nTokens: {usage.input_tokens} in ({cache_read} cached, {cache_write} written to cache)"
        f" / {usage.output_tokens} out"
        f" — billed input: {billed_input}"
    )

    logger.info("\nReminder: close or clear your Safari tabs now that they've been saved.")


if __name__ == "__main__":
    main()
