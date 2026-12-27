"""Unit tests for scripts.generate_stats_svg."""

from __future__ import annotations

import json
import unittest
from unittest.mock import MagicMock, patch
from xml.etree import ElementTree

from scripts.generate_stats_svg import (
    YearlyStats,
    fetch_yearly_stats,
    format_count,
    parse_graphql_stats,
    render_stats_svg,
    validate_username,
)


class GenerateStatsSvgTests(unittest.TestCase):
    """Tests for yearly GitHub stats fetching and SVG rendering."""

    def test_format_count_formats_integers_with_commas(self) -> None:
        """Non-negative integers use exact comma-separated notation."""
        self.assertEqual(format_count(0), "0")
        self.assertEqual(format_count(801), "801")
        self.assertEqual(format_count(1000), "1,000")
        self.assertEqual(format_count(2340), "2,340")

    def test_format_count_rejects_negative_values(self) -> None:
        """Negative stat values raise ValueError."""
        with self.assertRaises(ValueError):
            format_count(-1)

    def test_validate_username_accepts_valid_and_rejects_malformed(self) -> None:
        """Valid GitHub handles pass and malformed inputs raise ValueError."""
        self.assertEqual(validate_username("ahmed-hassan19"), "ahmed-hassan19")
        for bad in ("", "-bad", "bad-", "bad name", "bad/name"):
            with self.assertRaises(ValueError):
                validate_username(bad)

    def test_parse_graphql_stats_keeps_commits_separate_from_restricted_totals(self) -> None:
        """Commits use totalCommitContributions only; contributions use calendar total."""
        payload = {
            "data": {
                "user": {
                    "name": "Ahmed Hassan",
                    "login": "ahmed-hassan19",
                    "contributionsCollection": {
                        "contributionCalendar": {"totalContributions": 2340},
                        "totalCommitContributions": 801,
                        "restrictedContributionsCount": 1201,
                        "totalPullRequestContributions": 220,
                        "totalIssueContributions": 66,
                        "totalPullRequestReviewContributions": 37,
                    },
                },
            },
        }
        stats = parse_graphql_stats(payload, year=2026)
        self.assertEqual(
            stats,
            YearlyStats(
                display_name="Ahmed Hassan",
                year=2026,
                contributions=2340,
                commits=801,
                prs=220,
                issues=66,
                reviews=37,
            ),
        )

    def test_parse_graphql_stats_raises_on_graphql_errors(self) -> None:
        """GraphQL error arrays raise RuntimeError."""
        with self.assertRaises(RuntimeError):
            parse_graphql_stats({"errors": [{"message": "Bad credentials"}]}, year=2026)

    def test_parse_graphql_stats_raises_when_user_missing(self) -> None:
        """Missing user objects raise TypeError."""
        with self.assertRaises(TypeError):
            parse_graphql_stats({"data": {"user": None}}, year=2026)

    def test_render_stats_svg_produces_valid_xml_for_current_year(self) -> None:
        """Current-year SVG escapes XML characters and displays comma counts."""
        stats = YearlyStats(
            display_name="Ahmed <Hassan>",
            year=2026,
            contributions=2340,
            commits=801,
            prs=220,
            issues=66,
            reviews=37,
        )
        svg = render_stats_svg(stats, current_year=2026)
        root = ElementTree.fromstring(svg)  # noqa: S314
        self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
        self.assertIn(
            "<title id=\"titleId\">Ahmed &lt;Hassan&gt;'s GitHub Stats (this year)</title>",
            svg,
        )
        self.assertIn('class="header">GitHub Stats (this year)</text>', svg)
        self.assertIn(">Contributions:</text>", svg)
        self.assertIn("2,340", svg)
        self.assertIn(">Commits:</text>", svg)
        self.assertIn("801", svg)
        self.assertIn("220", svg)
        self.assertIn("66", svg)
        self.assertIn("37", svg)
        self.assertIn("#1a1b27", svg)
        self.assertIn("#70a5fd", svg)
        self.assertIn("#bf91f3", svg)
        self.assertIn("#38bdae", svg)

    def test_render_stats_svg_labels_historical_year_explicitly(self) -> None:
        """Historical-year exports show the numeric year instead of 'this year'."""
        stats = YearlyStats(
            display_name="Ahmed Hassan",
            year=2025,
            contributions=1500,
            commits=500,
            prs=80,
            issues=20,
            reviews=15,
        )
        svg = render_stats_svg(stats, current_year=2026)
        self.assertIn("<title id=\"titleId\">Ahmed Hassan's GitHub Stats (2025)</title>", svg)
        self.assertIn('class="header">GitHub Stats (2025)</text>', svg)

    def test_fetch_yearly_stats_queries_calendar_year_bounds(self) -> None:
        """HTTPS request uses calendar year start and end timestamps."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = json.dumps(
            {
                "data": {
                    "user": {
                        "name": "Ahmed Hassan",
                        "login": "ahmed-hassan19",
                        "contributionsCollection": {
                            "contributionCalendar": {"totalContributions": 250},
                            "totalCommitContributions": 100,
                            "totalPullRequestContributions": 12,
                            "totalIssueContributions": 5,
                            "totalPullRequestReviewContributions": 9,
                        },
                    },
                },
            },
        ).encode("utf-8")

        mock_conn = MagicMock()
        mock_conn.getresponse.return_value = mock_response

        with patch(
            "scripts.generate_stats_svg.http.client.HTTPSConnection",
            return_value=mock_conn,
        ):
            stats = fetch_yearly_stats("ahmed-hassan19", "test-token", year=2026)

        self.assertEqual(stats.contributions, 250)
        self.assertEqual(stats.commits, 100)
        self.assertEqual(stats.year, 2026)
        sent_body = json.loads(mock_conn.request.call_args.kwargs["body"])
        self.assertEqual(sent_body["variables"]["from"], "2026-01-01T00:00:00Z")
        self.assertEqual(sent_body["variables"]["to"], "2026-12-31T23:59:59Z")
        mock_conn.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
