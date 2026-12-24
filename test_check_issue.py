import io
import json
import ssl
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import check_issue


SAMPLE = Path(__file__).with_name("sample_issue.json")


class CheckIssueTests(unittest.TestCase):
    def test_parse_issue_url(self):
        self.assertEqual(
            check_issue.parse_issue_url("https://github.com/owner/repo/issues/19/#issuecomment-1"),
            ("owner/repo", 19),
        )
        for url in (
            "https://github.com/owner/repo/pull/19",
            "https://github.com.example.org/owner/repo/issues/19",
            "https://github.com/owner/../issues/19",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                check_issue.parse_issue_url(url)

    def test_find_matching_open_pulls(self):
        examples = [
            ("Tracks #19", None, "open"),
            ("Update docs", "Fixes OWNER/Repo#19", "open"),
            ("Update docs", "https://github.com/owner/repo/issues/19#issuecomment-5", "open"),
            ("Tracks #190", None, "open"),
            ("Tracks other/repo#19", None, "open"),
            ("Update docs", "https://github.com/other/repo/issues/19", "open"),
            ("Tracks #19", None, "closed"),
            ("19 examples", None, "open"),
        ]
        pulls = [
            {"number": i, "title": title, "body": body, "state": state}
            for i, (title, body, state) in enumerate(examples)
        ]
        matches = check_issue.matching_pulls(pulls, "owner/repo", 19)
        self.assertEqual([pull["number"] for pull in matches], [0, 1, 2])

    def test_label_highlighting(self):
        for label in ("SWoC", "SWoC27", "swoc-7", "difficulty: easy", "level: medium", "level 1", "good first issue"):
            with self.subTest(label=label):
                self.assertTrue(check_issue.is_highlighted_label(label))
        for label in ("bug", "documentation", "frontend"):
            with self.subTest(label=label):
                self.assertFalse(check_issue.is_highlighted_label(label))

    def test_assignment_and_verdicts(self):
        cases = [
            ("open", [], [], "Unassigned", "Ready to ask for assignment"),
            ("open", ["shaurya-dhyani", "someone"], [], "Assigned to me", "Ready to code"),
            ("open", ["someone"], [], "Assigned to someone else", "Wait"),
            ("closed", ["Shaurya-Dhyani"], [], "Assigned to me", "Wait"),
            (
                "open",
                ["Shaurya-Dhyani"],
                [{"number": 34, "title": "Fixes #19", "state": "open", "html_url": "https://github.com/owner/repo/pull/34", "user": {"login": "shaurya-dhyani"}}],
                "Assigned to me",
                "Your PR is already open (#34), wait for review",
            ),
            (
                "open",
                [],
                [{"number": 12, "title": "Fixes #19", "state": "open", "html_url": "https://github.com/owner/repo/pull/12", "user": {"login": "Shaurya-Dhyani"}}],
                "Unassigned",
                "Your PR is already open (#12), but you are not assigned yet",
            ),
            (
                "open",
                ["Shaurya-Dhyani"],
                [{"number": 99, "title": "Fixes #19", "state": "open", "html_url": "https://github.com/owner/repo/pull/99", "user": {"login": "other-dev"}}],
                "Assigned to me",
                "Wait (another contributor has an open PR)",
            ),
        ]
        for state, users, pulls, assignment, verdict in cases:
            with self.subTest(state=state, users=users, pulls=pulls), redirect_stdout(io.StringIO()) as output:
                issue = {
                    "title": "Write docs",
                    "state": state,
                    "assignees": [{"login": user} for user in users],
                    "comments": 2,
                    "labels": [],
                }
                check_issue.print_checklist(issue, pulls, "owner/repo", 19, check_issue.DEFAULT_USERNAME)
                self.assertIn(f"Assignment: {assignment}", output.getvalue())
                self.assertIn(f"Verdict: {verdict}", output.getvalue())

    @patch("check_issue.urlopen")
    def test_offline_checklist(self, urlopen):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(check_issue.main(["--offline", str(SAMPLE)]), 0)
        urlopen.assert_not_called()
        for item in (
            "Add a keyboard shortcuts guide (open)",
            "Assignment: Unassigned",
            "Issue comments: 3",
            "Matching open PRs: 1",
            "#24 [draft]",
            "[SWoC], [easy], [good first issue], documentation",
            "Verdict: Wait",
        ):
            self.assertIn(item, output.getvalue())

    @patch("check_issue.urlopen")
    def test_offline_json_output(self, urlopen):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(check_issue.main(["--offline", str(SAMPLE), "--json"]), 0)
        urlopen.assert_not_called()
        data = json.loads(output.getvalue())
        self.assertEqual(data["number"], 19)
        self.assertEqual(data["comments"], 3)
        self.assertEqual(len(data["matching_pulls"]), 1)

    @patch("check_issue.fetch_json")
    def test_live_mode_paginates_and_uses_explicit_username(self, fetch_json):
        next_page = "https://api.github.com/repositories/123/pulls?state=open&page=2"
        issue = {
            "title": "Write docs",
            "state": "open",
            "comments": 0,
            "labels": [{"name": "difficulty: easy"}],
            "assignees": [{"login": "Contributor"}],
        }
        pull = {
            "number": 24,
            "title": "Fixes #19",
            "state": "open",
            "html_url": "https://github.com/owner/repo/pull/24",
            "user": {"login": "someone-else"},
        }
        fetch_json.side_effect = [(issue, ""), ([], f'<{next_page}>; rel="next"'), ([pull], "")]
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(
                check_issue.main(["https://github.com/owner/repo/issues/19", "--username", "contributor"]),
                0,
            )
        urls = [call.args[0] for call in fetch_json.call_args_list]
        self.assertEqual(urls, [
            "https://api.github.com/repos/owner/repo/issues/19",
            "https://api.github.com/repos/owner/repo/pulls?state=open&per_page=100",
            next_page,
        ])
        self.assertIn("Assigned to me (@Contributor)", output.getvalue())
        self.assertIn("[difficulty: easy]", output.getvalue())
        self.assertIn("Wait (another contributor has an open PR)", output.getvalue())

    @patch("check_issue._open_json")
    @patch("check_issue.ssl.create_default_context")
    def test_ssl_fallback_retries_with_macos_ca_bundle(self, create_ctx, open_json):
        cert_err = ssl.SSLCertVerificationError(1, "unable to get local issuer certificate")
        open_json.side_effect = [URLError(cert_err), ({"ok": True}, "")]
        with patch.object(Path, "is_file", return_value=True):
            data, link = check_issue.fetch_json("https://api.github.com/repos/owner/repo/issues/19")
        self.assertEqual(data, {"ok": True})
        self.assertEqual(link, "")
        create_ctx.assert_called_once_with(cafile=str(check_issue.MACOS_CA_BUNDLE))
        self.assertEqual(open_json.call_count, 2)

    @patch("check_issue.urlopen")
    def test_rate_limit_returns_error_with_reset_time(self, urlopen):
        url = "https://github.com/owner/repo/issues/19"
        headers = {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1766611200"}
        http_error = HTTPError(url, 403, "Forbidden", headers, None)
        urlopen.side_effect = http_error
        try:
            with redirect_stderr(io.StringIO()) as error, redirect_stdout(io.StringIO()) as output:
                self.assertEqual(check_issue.main([url]), 1)
        finally:
            http_error.close()
        self.assertIn("rate limit", error.getvalue())
        self.assertIn("UTC", error.getvalue())
        self.assertEqual(output.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
