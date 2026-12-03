"""Generate a Tokyo Night GitHub yearly stats SVG card from the GitHub GraphQL API."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import UTC, datetime
import http.client
import json
import logging
import os
from pathlib import Path
import re
from typing import Any
from xml.sax.saxutils import escape

LOGGER = logging.getLogger(__name__)

GITHUB_API_HOST = "api.github.com"
GITHUB_GRAPHQL_PATH = "/graphql"
USERNAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
MIN_GITHUB_YEAR = 2008
MAX_GITHUB_YEAR = 2100
HTTP_OK_MIN = 200
HTTP_OK_MAX = 299

TOKYONIGHT_THEME: dict[str, str] = {
    "bg": "#1a1b27",
    "border": "#292e42",
    "title": "#70a5fd",
    "icon": "#bf91f3",
    "text": "#38bdae",
}

OCTICON_PATHS: dict[str, str] = {
    "contributions": (
        '<path fill-rule="evenodd" d="M6 2c.306 0 .582.187.696.471L10 10.731'
        "l1.304-3.26A.751.751 0 0 1 12 7h3.25a.75.75 0 0 1 0 1.5h-2.742"
        "l-1.812 4.528a.751.751 0 0 1-1.392 0L6 4.77 4.696 8.03A.75.75 0 0 1 "
        '4 8.5H.75a.75.75 0 0 1 0-1.5h2.742l1.812-4.529A.751.751 0 0 1 6 2Z"/>'
    ),
    "commits": (
        '<path fill-rule="evenodd" d="M1.643 3.143L.427 1.927A.25.25 0 000 2.104V5.75'
        'c0 .138.112.25.25.25h3.646a.25.25 0 00.177-.427L2.715 4.215a6.5 6.5 0 '
        '11-1.18 4.458.75.75 0 10-1.493.154 8.001 8.001 0 101.6-5.684zM7.75 4a.75.75 '
        '0 01.75.75v2.992l2.028.812a.75.75 0 01-.557 1.392l-2.5-1A.75.75 0 017 '
        '8.25v-3.5A.75.75 0 017.75 4z"/>'
    ),
    "prs": (
        '<path fill-rule="evenodd" d="M7.177 3.073L9.573.677A.25.25 0 0110 '
        '.854v4.792a.25.25 0 01-.427.177L7.177 3.427a.25.25 0 010-.354zM3.75 2.5'
        'a.75.75 0 100 1.5.75.75 0 000-1.5zm-2.25.75a2.25 2.25 0 113 2.122v5.256'
        'a2.251 2.251 0 11-1.5 0V5.372A2.25 2.25 0 011.5 3.25zM11 2.5h-1V4h1a1 1 '
        '0 011 1v5.628a2.251 2.251 0 101.5 0V5A2.5 2.5 0 0011 2.5zm1 10.25a.75.75 '
        '0 111.5 0 .75.75 0 01-1.5 0zM3.75 12a.75.75 0 100 1.5.75.75 0 000-1.5z"/>'
    ),
    "issues": (
        '<path fill-rule="evenodd" d="M8 1.5a6.5 6.5 0 100 13 6.5 6.5 0 000-13zM0 '
        '8a8 8 0 1116 0A8 8 0 010 8zm9 3a1 1 0 11-2 0 1 1 0 012 0zm-.25-6.25'
        'a.75.75 0 00-1.5 0v3.5a.75.75 0 001.5 0v-3.5z"/>'
    ),
    "reviews": (
        '<path fill-rule="evenodd" d="M8 2c1.981 0 3.671.992 4.933 2.078 1.27 '
        '1.091 2.187 2.345 2.637 3.023a1.62 1.62 0 0 1 0 1.798c-.45.678-1.367 '
        '1.932-2.637 3.023C11.67 13.008 9.981 14 8 14c-1.981 0-3.671-.992-4.933'
        '-2.078C1.797 10.83.88 9.576.43 8.898a1.62 1.62 0 0 1 0-1.798c.45-.677 '
        '1.367-1.931 2.637-3.022C4.33 2.992 6.019 2 8 2ZM1.679 7.932a.12.12 0 0 '
        '0 0 .136c.411.622 1.241 1.75 2.366 2.717C5.176 11.758 6.527 12.5 8 12.5'
        'c1.473 0 2.825-.742 3.955-1.715 1.124-.967 1.954-2.096 2.366-2.717'
        'a.12.12 0 0 0 0-.136c-.412-.621-1.242-1.75-2.366-2.717C10.824 4.242 '
        '9.473 3.5 8 3.5c-1.473 0-2.825.742-3.955 1.715-1.124.967-1.954 2.096'
        '-2.366 2.717ZM8 10a2 2 0 1 1-.001-3.999A2 2 0 0 1 8 10Z"/>'
    ),
}

YEARLY_STATS_QUERY = """
query YearlyStats($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    name
    login
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        totalContributions
      }
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      totalPullRequestReviewContributions
    }
  }
}
"""


@dataclass(frozen=True)
class YearlyStats:
    """Immutable yearly GitHub contribution counters."""

    display_name: str
    year: int
    contributions: int
    commits: int
    prs: int
    issues: int
    reviews: int


@dataclass(frozen=True)
class StatRow:
    """Single rendered row inside the SVG card."""

    icon_key: str
    label: str
    value: str


def validate_username(username: str) -> str:
    """Validate and normalize a GitHub login name."""
    cleaned = username.strip()
    if not USERNAME_RE.match(cleaned):
        msg = f"Invalid GitHub username: {username!r}"
        raise ValueError(msg)
    return cleaned


def format_count(value: int) -> str:
    """Format a non-negative integer count with comma grouping."""
    if value < 0:
        msg = f"Stat count cannot be negative: {value}"
        raise ValueError(msg)
    return f"{value:,}"


def parse_graphql_stats(
    payload: dict[str, Any],
    year: int,
    display_name_override: str | None = None,
) -> YearlyStats:
    """Extract YearlyStats from a GitHub GraphQL API response payload."""
    if errors := payload.get("errors"):
        messages = "; ".join(
            str(err.get("message", "Unknown GraphQL error")) for err in errors
        )
        msg = f"GitHub GraphQL error: {messages}"
        raise RuntimeError(msg)

    user = (payload.get("data") or {}).get("user")
    if not isinstance(user, dict):
        msg = "GitHub GraphQL response did not contain a user object"
        raise TypeError(msg)

    contrib = user.get("contributionsCollection")
    if not isinstance(contrib, dict):
        msg = "GitHub GraphQL response did not contain contributionsCollection"
        raise TypeError(msg)

    calendar = contrib.get("contributionCalendar")
    if not isinstance(calendar, dict):
        msg = "GitHub GraphQL response did not contain contributionCalendar"
        raise TypeError(msg)

    name = (display_name_override or user.get("name") or user.get("login") or "").strip()
    if not name:
        msg = "Unable to resolve display name for stats card"
        raise ValueError(msg)

    return YearlyStats(
        display_name=name,
        year=year,
        contributions=int(calendar.get("totalContributions", 0)),
        commits=int(contrib.get("totalCommitContributions", 0)),
        prs=int(contrib.get("totalPullRequestContributions", 0)),
        issues=int(contrib.get("totalIssueContributions", 0)),
        reviews=int(contrib.get("totalPullRequestReviewContributions", 0)),
    )


def fetch_yearly_stats(
    username: str,
    token: str,
    year: int,
    display_name_override: str | None = None,
    timeout_seconds: int = 20,
) -> YearlyStats:
    """Query the GitHub GraphQL API over HTTPS for a single calendar year."""
    valid_user = validate_username(username)
    if year < MIN_GITHUB_YEAR or year > MAX_GITHUB_YEAR:
        msg = f"Year out of valid range: {year}"
        raise ValueError(msg)

    body = json.dumps(
        {
            "query": YEARLY_STATS_QUERY,
            "variables": {
                "login": valid_user,
                "from": f"{year}-01-01T00:00:00Z",
                "to": f"{year}-12-31T23:59:59Z",
            },
        },
    )
    headers = {
        "Authorization": f"bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "github-profile-stats-generator",
    }

    conn = http.client.HTTPSConnection(GITHUB_API_HOST, timeout=timeout_seconds)
    try:
        conn.request("POST", GITHUB_GRAPHQL_PATH, body=body, headers=headers)
        response = conn.getresponse()
        raw = response.read().decode("utf-8")
        if not (HTTP_OK_MIN <= response.status <= HTTP_OK_MAX):
            msg = f"GitHub GraphQL HTTP {response.status}: {raw[:200]}"
            raise RuntimeError(msg)
    except OSError as exc:
        msg = f"Failed to fetch GitHub GraphQL stats: {exc}"
        raise RuntimeError(msg) from exc
    finally:
        conn.close()

    payload = json.loads(raw)
    return parse_graphql_stats(
        payload,
        year=year,
        display_name_override=display_name_override,
    )


def render_stats_svg(
    stats: YearlyStats,
    current_year: int | None = None,
) -> str:
    """Render a Tokyo Night SVG stats card from YearlyStats."""
    ref_year = datetime.now(UTC).year if current_year is None else current_year
    period_label = "this year" if stats.year == ref_year else str(stats.year)

    rows = (
        StatRow(
            "contributions",
            "Total Contributions",
            format_count(stats.contributions),
        ),
        StatRow("commits", "Total Commits", format_count(stats.commits)),
        StatRow("prs", "Total PRs", format_count(stats.prs)),
        StatRow("issues", "Total Issues", format_count(stats.issues)),
        StatRow("reviews", "PR Reviews", format_count(stats.reviews)),
    )

    a11y_title = escape(f"{stats.display_name}'s GitHub Stats ({period_label})")
    card_title = escape(f"GitHub Stats ({period_label})")
    desc_text = escape(", ".join(f"{row.label}: {row.value}" for row in rows))

    row_groups: list[str] = []
    for idx, row in enumerate(rows):
        y_offset = 58 + idx * 28
        icon_tag = (
            '<svg class="icon" x="0" y="0" width="16" height="16" viewBox="0 0 16 16">'
            f"{OCTICON_PATHS[row.icon_key]}</svg>"
        )
        row_groups.append(
            f'  <g transform="translate(25, {y_offset})">\n'
            f"    {icon_tag}\n"
            f'    <text class="stat bold" x="25" y="12.5">{escape(row.label)}:</text>\n'
            f'    <text class="stat bold" x="205" y="12.5">{escape(row.value)}</text>\n'
            "  </g>",
        )

    rows_svg = "\n".join(row_groups)
    theme = TOKYONIGHT_THEME
    header_font = "font: 600 17.5px 'Segoe UI', Ubuntu, Sans-Serif;"
    stat_font = "font: 600 14px 'Segoe UI', Ubuntu, 'Helvetica Neue', Sans-Serif;"
    return (
        '<svg width="320" height="212" viewBox="0 0 320 212" fill="none" '
        'xmlns="http://www.w3.org/2000/svg" role="img" '
        'aria-labelledby="titleId descId">\n'
        f'  <title id="titleId">{a11y_title}</title>\n'
        f'  <desc id="descId">{desc_text}</desc>\n'
        "  <style>\n"
        f"    .header {{ {header_font} fill: {theme['title']}; }}\n"
        f"    .stat {{ {stat_font} fill: {theme['text']}; }}\n"
        "    .bold { font-weight: 700; }\n"
        f"    .icon {{ fill: {theme['icon']}; }}\n"
        "  </style>\n"
        '  <rect x="0.5" y="0.5" rx="4.5" width="319" height="211" '
        f'fill="{theme["bg"]}" stroke="{theme["border"]}" />\n'
        f'  <text x="25" y="36" class="header">{card_title}</text>\n'
        f"{rows_svg}\n"
        "</svg>\n"
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Generate a yearly GitHub stats SVG card.",
    )
    parser.add_argument("--username", required=True, help="GitHub login name")
    parser.add_argument(
        "--display-name",
        default=None,
        help="Optional display name override",
    )
    parser.add_argument(
        "--year",
        type=int,
        default=datetime.now(UTC).year,
        help="Calendar year to summarize (default: current UTC year)",
    )
    parser.add_argument("--output", required=True, help="Output SVG file path")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    args = parse_args(argv)
    token = os.environ["GH_TOKEN"]
    stats = fetch_yearly_stats(
        username=args.username,
        token=token,
        year=args.year,
        display_name_override=args.display_name,
    )
    svg = render_stats_svg(stats)
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(svg, encoding="utf-8")
    LOGGER.info(
        "Wrote %s (%s contributions, %s commits, %s PRs, %s issues, %s reviews)",
        output_path,
        stats.contributions,
        stats.commits,
        stats.prs,
        stats.issues,
        stats.reviews,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
