"""Offline fake Slack and Jira desks for the Lychee demo (fictional company Northwind)."""
from __future__ import annotations

from pathlib import Path

DESKS_DIR = Path(__file__).resolve().parent


def slack_url() -> str:
    return (DESKS_DIR / "slack.html").as_uri()


def jira_url() -> str:
    return (DESKS_DIR / "jira.html").as_uri()
