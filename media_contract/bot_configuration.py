"""Shared settings contract for the bot and owner dashboard."""
import re

MODULES = {
    "moderation": "Moderation",
    "automod": "Message filters and join-rate alerts",
    "logging": "Server activity logs",
    "welcome": "Welcome and farewell",
    "roles": "Automatic and self-service roles",
    "voice": "Temporary voice channels",
    "utilities": "General utilities",
    "tickets": "Support tickets",
    "scheduled": "Reminders and scheduled announcements",
    "bookmarks": "Private bookmarks",
    "custom": "Custom commands",
    "feeds": "RSS and GitHub releases",
    "translation": "Translation",
}
CHANNELS = ("log_channel", "welcome_channel", "farewell_channel", "voice_lobby",
            "ticket_category", "feed_channel", "auto_role", "self_role", "raid_role")
TEXT = {"welcome_text": 500, "farewell_text": 500, "words": 1000, "github_repo": 150,
        "rss_feed": 250}
ID = re.compile(r"[1-9][0-9]{16,19}")
RSS_FEEDS = {
    "https://github.blog/feed/": "GitHub Blog",
    "https://www.archlinux.org/feeds/news/": "Arch Linux",
    "https://www.fedoramagazine.org/feed/": "Fedora Magazine",
}


def defaults():
    return {"modules": {key: False for key in MODULES},
            **dict.fromkeys(CHANNELS, ""), **dict.fromkeys(TEXT, ""),
            "block_links": False, "spam_limit": 6, "raid_limit": 10}


def validate(data):
    if not isinstance(data, dict) or set(data) != set(defaults()):
        raise ValueError("Invalid configuration fields.")
    modules = data["modules"]
    if not isinstance(modules, dict) or set(modules) != set(MODULES) or any(
        type(value) is not bool for value in modules.values()
    ):
        raise ValueError("Invalid module switches.")
    for field in CHANNELS:
        value = data[field]
        if not isinstance(value, str) or (value and not ID.fullmatch(value)):
            raise ValueError(f"Invalid Discord ID: {field}.")
    for field, limit in TEXT.items():
        if not isinstance(data[field], str) or len(data[field]) > limit:
            raise ValueError(f"Invalid {field}.")
    if data["rss_feed"] and data["rss_feed"] not in RSS_FEEDS:
        raise ValueError("Choose a supported public RSS feed.")
    if data["github_repo"] and not re.fullmatch(r"[\w.-]+/[\w.-]+", data["github_repo"], re.ASCII):
        raise ValueError("Use owner/repository for GitHub.")
    if type(data["block_links"]) is not bool:
        raise ValueError("Invalid link filter.")
    for field in ("spam_limit", "raid_limit"):
        if type(data[field]) is not int or not 3 <= data[field] <= 30:
            raise ValueError("Rate limits must be between 3 and 30.")
    return data
