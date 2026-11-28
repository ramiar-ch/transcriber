"""Shared names for the helper, Notion, and default network bind."""

HELPER_HOST = "127.0.0.1"
DEFAULT_PORT = 17321
TIMEZONE = "Europe/London"
NOTION_VERSION = "2022-06-28"
NOTION_API = "https://api.notion.com/v1"

PROP_TITLE = "Lesson"
PROP_STUDENT = "Student"
PROP_DATE = "Lesson Date"
PROP_LINK = "Meet Link"
PROP_STATUS = "Status"

STATUS_NEW = "New"
STATUS_DRAFTED = "Report drafted"
STATUS_SENT = "Report sent"
STATUS_NEEDS_MATCH = "Needs matching"
STATUS_OPTIONS = (
    (STATUS_NEW, "blue"),
    (STATUS_DRAFTED, "yellow"),
    (STATUS_SENT, "green"),
    (STATUS_NEEDS_MATCH, "red"),
)

# Notion rich-text objects reject anything over 2,000 characters.
NOTION_TEXT_LIMIT = 2000
NOTION_TEXT_CHUNK = 1900
NOTION_BLOCK_BATCH = 100

MODEL_FILES = {
    "tiny.en": "ggml-tiny.en.bin",
    "base.en": "ggml-base.en.bin",
    "small.en": "ggml-small.en.bin",
    "medium.en": "ggml-medium.en.bin",
    "large-v3": "ggml-large-v3.bin",
    "large-v3-turbo": "ggml-large-v3-turbo.bin",
}
