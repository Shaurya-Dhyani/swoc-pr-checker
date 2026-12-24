# swoc-pr-checker
A lightweight Python CLI tool that helps SWoC contributors check issue assignment, competing PRs, and labels before starting work.

## Usage

Run these commands from the project directory with Python 3. Everything uses the standard library with no external packages required.

```sh
python3 check_issue.py https://github.com/ManoharVit/Vellakshya/issues/19
python3 check_issue.py https://github.com/ManoharVit/Vellakshya/issues/19 --username YOUR_GITHUB_USERNAME
python3 check_issue.py https://github.com/ManoharVit/Vellakshya/issues/19 --json
python3 check_issue.py --offline sample_issue.json
```

Replace the example URL with the issue you want to check. The default username is `Shaurya-Dhyani`. The offline command reads the included sample snapshot without a network connection.

## Reading the checklist

* **Ready to ask for assignment** means the issue is open and unassigned, with no matching open PRs.
* **Ready to code** means the issue is open and assigned to you, with no matching open PRs.
* **Your PR is already open** distinguishes your own open PR from competing PRs (and reminds you if you are not assigned yet).
* **Wait** means the issue is closed, assigned only to other people, or has an open PR from another contributor.

Square brackets highlight SWoC and difficulty labels including `SWoC`, `SWoC27`, `difficulty: easy`, `level: medium`, `level 1`, and `good first issue` regardless of capitalization.

On macOS Python builds that lack default CA certificates, the tool automatically retries using `/etc/ssl/cert.pem`. If GitHub returns an error or rate limit, it prints a helpful message (including the UTC reset time when provided) and exits with a nonzero status.

## Tests

```sh
python3 -m unittest -v
```
