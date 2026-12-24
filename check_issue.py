#!/usr/bin/env python3
"""Check a public GitHub issue before asking for assignment or starting work."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import ssl
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


DEFAULT_USERNAME = "Shaurya-Dhyani"
HIGHLIGHT_LABEL_PATTERN = re.compile(
    r"(?:^|\b)(?:swoc\w*|good first issue|easy|medium|hard|level\s*[: ]?\s*\d+|level\s*:\s*(?:easy|medium|hard)|difficulty\s*:\s*(?:easy|medium|hard))(?:$|\b)",
    re.IGNORECASE,
)
MACOS_CA_BUNDLE = Path("/etc/ssl/cert.pem")
REPOSITORY = r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+"
ISSUE_PATH = re.compile(rf"/({REPOSITORY})/issues/([1-9][0-9]*)/?")
ISSUE_REFERENCE = re.compile(
    rf"https?://(?:www\.)?github\.com/(?P<link_repo>{REPOSITORY})/issues/"
    r"(?P<link_number>[1-9][0-9]*)\b(?![/-])"
    rf"|(?<![\w/#-])(?:(?P<ref_repo>{REPOSITORY}))?"
    r"#(?P<ref_number>[1-9][0-9]*)\b",
    re.IGNORECASE,
)


def parse_issue_url(url):
    parsed = urlsplit(url.strip())
    match = ISSUE_PATH.fullmatch(parsed.path)
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.netloc.lower() not in {"github.com", "www.github.com"}
        or match is None
    ):
        raise ValueError("Expected a GitHub issue URL like https://github.com/owner/repo/issues/19.")
    repository, number = match.groups()
    if repository.split("/")[1] in {".", ".."}:
        raise ValueError("The GitHub issue URL must include a repository name.")
    return repository, int(number)


def is_highlighted_label(name):
    return bool(HIGHLIGHT_LABEL_PATTERN.search(name.strip()))


def _open_json(request, context=None):
    with urlopen(request, timeout=15, context=context) as response:
        return json.load(response), response.headers.get("Link", "")


def fetch_json(url):
    request = Request(
        url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "swoc-pr-checker"},
    )
    try:
        return _open_json(request)
    except URLError as error:
        if (
            isinstance(error.reason, ssl.SSLCertVerificationError)
            and MACOS_CA_BUNDLE.is_file()
        ):
            context = ssl.create_default_context(cafile=str(MACOS_CA_BUNDLE))
            return _open_json(request, context=context)
        raise


def fetch_issue_and_pulls(repository, number):
    base = f"https://api.github.com/repos/{repository}"
    issue, _ = fetch_json(f"{base}/issues/{number}")
    validate_issue(issue)
    pulls = []
    url = f"{base}/pulls?state=open&per_page=100"
    while url:
        page, links = fetch_json(url)
        pulls.extend(page)
        next_link = re.search(r'<([^>]+)>\s*;\s*rel="next"', links)
        url = next_link.group(1) if next_link else None
    return issue, pulls


def validate_issue(issue):
    if "pull_request" in issue:
        raise ValueError("That number belongs to a pull request. Enter an issue URL.")
    if issue["state"] not in {"open", "closed"}:
        raise ValueError("Issue state must be open or closed.")


def matching_pulls(pulls, repository, number):
    repository = repository.casefold()
    matches = []
    for pull in pulls:
        if pull["state"] != "open":
            continue
        description = f'{pull["title"]}\n{pull.get("body") or ""}'
        for match in ISSUE_REFERENCE.finditer(description):
            ref_repo = match["link_repo"] or match["ref_repo"] or repository
            ref_number = match["link_number"] or match["ref_number"]
            if ref_number == str(number) and ref_repo.casefold() == repository:
                matches.append(pull)
                break
    return matches


def build_report(issue, pulls, repository, number, username):
    user_cf = username.casefold()
    assignees = [user["login"] for user in issue["assignees"]]
    assigned_to_me = user_cf in {name.casefold() for name in assignees}
    if not assignees:
        assignment = "Unassigned"
    else:
        assignment = "Assigned to me" if assigned_to_me else "Assigned to someone else"
        assignment += " (" + ", ".join(f"@{name}" for name in assignees) + ")"

    raw_labels = [label["name"] for label in issue["labels"]]
    highlighted_labels = [name for name in raw_labels if is_highlighted_label(name)]
    matches = matching_pulls(pulls, repository, number)

    formatted_pulls = []
    my_pulls = []
    other_pulls = []
    for pull in matches:
        author = (pull.get("user") or {}).get("login") or ""
        is_mine = bool(author) and author.casefold() == user_cf
        item = {
            "number": pull["number"],
            "title": pull["title"],
            "url": pull["html_url"],
            "draft": bool(pull.get("draft")),
            "author": author,
            "is_mine": is_mine,
        }
        formatted_pulls.append(item)
        if is_mine:
            my_pulls.append(item)
        else:
            other_pulls.append(item)

    reasons = []
    if issue["state"] == "closed":
        reasons.append("the issue is closed")
    if assignees and not assigned_to_me:
        reasons.append("the issue is assigned to someone else")
    if other_pulls:
        reasons.append("another contributor has an open PR")

    if reasons:
        verdict = f"Wait ({', '.join(reasons)})"
    elif my_pulls:
        nums = ", ".join(f"#{p['number']}" for p in my_pulls)
        if assigned_to_me:
            verdict = f"Your PR is already open ({nums}), wait for review"
        else:
            verdict = f"Your PR is already open ({nums}), but you are not assigned yet"
    elif assigned_to_me:
        verdict = "Ready to code"
    else:
        verdict = "Ready to ask for assignment"

    return {
        "repository": repository,
        "number": number,
        "title": issue["title"],
        "state": issue["state"],
        "assignment": assignment,
        "assigned_to_me": assigned_to_me,
        "assignees": assignees,
        "comments": issue["comments"],
        "matching_pulls": formatted_pulls,
        "labels": raw_labels,
        "highlighted_labels": highlighted_labels,
        "verdict": verdict,
    }


def print_checklist(issue, pulls, repository, number, username, as_json=False):
    report = build_report(issue, pulls, repository, number, username)
    if as_json:
        print(json.dumps(report, indent=2))
        return

    labels = [
        f"[{name}]" if name in report["highlighted_labels"] else name
        for name in report["labels"]
    ]
    print(f"1. Issue: {report['repository']}#{report['number']}: {report['title']} ({report['state']})")
    print(f"2. Assignment: {report['assignment']}")
    print(f"3. Issue comments: {report['comments']}")
    print(f"4. Matching open PRs: {len(report['matching_pulls'])}")
    for pull in report["matching_pulls"]:
        tags = []
        if pull["draft"]:
            tags.append("draft")
        if pull["is_mine"]:
            tags.append("yours")
        tag_str = f" [{', '.join(tags)}]" if tags else ""
        print(f"   * #{pull['number']}{tag_str} {pull['title']} ({pull['url']})")
    print(f"5. Labels: {', '.join(labels) or 'None'}")
    print(f"6. Verdict: {report['verdict']}")


def format_rate_limit_message(headers):
    reset_raw = headers.get("X-RateLimit-Reset") if headers else None
    if reset_raw and reset_raw.isdigit():
        reset_time = datetime.fromtimestamp(int(reset_raw), tz=timezone.utc).strftime("%H:%M UTC")
        return f"GitHub API rate limit reached. Resets around {reset_time}, or use --offline FILE."
    return "GitHub API rate limit reached. Try again later or use --offline FILE."


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("issue_url", nargs="?", help="GitHub issue URL")
    parser.add_argument("--username", default=DEFAULT_USERNAME, help=f"your GitHub username (default: {DEFAULT_USERNAME})")
    parser.add_argument("--offline", type=Path, metavar="FILE", help="read a local JSON snapshot instead of calling GitHub")
    parser.add_argument("--json", action="store_true", help="output the checklist as JSON")
    args = parser.parse_args(argv)
    if args.issue_url is None and args.offline is None:
        parser.error("provide an issue URL or --offline FILE")

    try:
        if args.offline is not None:
            if not args.json:
                print(f"Offline snapshot: {args.offline}")
            with args.offline.open(encoding="utf-8") as source:
                snapshot = json.load(source)
            issue, pulls = snapshot["issue"], snapshot["pull_requests"]
            validate_issue(issue)
            repository, number = parse_issue_url(issue["html_url"])
            if args.issue_url is not None:
                requested_repo, requested_number = parse_issue_url(args.issue_url)
                if (requested_repo.casefold(), requested_number) != (repository.casefold(), number):
                    raise ValueError("The supplied issue URL does not match the offline snapshot.")
        else:
            repository, number = parse_issue_url(args.issue_url)
            issue, pulls = fetch_issue_and_pulls(repository, number)
        print_checklist(issue, pulls, repository, number, args.username, as_json=args.json)
    except HTTPError as error:
        if error.code == 404:
            message = "GitHub could not find a public issue or repository (HTTP 404)."
        elif error.code == 429 or (
            error.code == 403 and error.headers.get("X-RateLimit-Remaining") == "0"
        ):
            message = format_rate_limit_message(error.headers)
        else:
            message = f"GitHub API returned HTTP {error.code}."
        print(f"Error: {message}", file=sys.stderr)
        return 1
    except (URLError, OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
