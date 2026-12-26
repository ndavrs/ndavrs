"""Rewrites the generated part of README.md from the public repositories tagged with TOPIC."""
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

USER = os.environ.get("GITHUB_REPOSITORY_OWNER", "ndavrs")
README = Path(__file__).with_name("README.md")
TOPIC = "endeavours"
START, END = "<!-- repos:start -->", "<!-- repos:end -->"
MAX_COMMITS = 8
MAX_COMMITS_PER_REPO = 2
RANK_DAYS = 30
ACTIVE_DAYS = 90
MAX_WIDTH = 76


def get(path):
    """Returns the parsed response, or None if the repository is empty or gone."""
    request = urllib.request.Request(
        f"https://api.github.com/{path}",
        headers={"Accept": "application/vnd.github+json", "User-Agent": USER},
    )
    if token := os.environ.get("GITHUB_TOKEN"):
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code in (404, 409):
            return None
        raise


def days_ago(now, days):
    return (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_commits(name, now):
    """Returns the commits of the last ACTIVE_DAYS, or the latest ones if there are none."""
    found, page = [], 1
    since = days_ago(now, ACTIVE_DAYS)
    while True:
        batch = get(f"repos/{name}/commits?since={since}&per_page=100&page={page}") or []
        found += batch
        if len(batch) < 100:
            break
        page += 1
    found = found or get(f"repos/{name}/commits?per_page={MAX_COMMITS * 4}") or []
    # Merge commits are left out, because they add no work of their own.
    return [c for c in found if len(c["parents"]) < 2]


def tagged_repos():
    # This endpoint returns public repositories only, so private names cannot leak.
    found, page = [], 1
    while True:
        batch = get(f"users/{USER}/repos?per_page=100&page={page}") or []
        found += [r for r in batch if TOPIC in r["topics"]]
        if len(batch) < 100:
            return found
        page += 1


def load(repos, now):
    commits = []
    for repo in repos:
        items = load_commits(repo["full_name"], now)
        dates = [c["commit"]["committer"]["date"] for c in items]
        repo["last_commit"] = max(dates, default="")
        # Most commits in the last 30 days first, then the last 90, then the latest commit.
        repo["activity"] = (
            sum(d >= days_ago(now, RANK_DAYS) for d in dates),
            sum(d >= days_ago(now, ACTIVE_DAYS) for d in dates),
            repo["last_commit"],
        )
        newest = sorted(zip(dates, items), key=lambda pair: pair[0], reverse=True)
        commits += [
            {"date": d, "repo": repo["name"], "message": c["commit"]["message"]}
            for d, c in newest[:MAX_COMMITS_PER_REPO]
        ]
    repos.sort(key=lambda r: r["activity"], reverse=True)
    commits.sort(key=lambda c: c["date"], reverse=True)
    return repos, commits[:MAX_COMMITS]


def clean(text):
    return " ".join((text or "").replace("`", "'").split())


def row(left, text):
    room = max(MAX_WIDTH - len(left) - 2, 20)
    text = text if len(text) <= room else text[: room - 1].rstrip() + "…"
    return f"{left}  {text}".rstrip()


def render(repos, commits, now):
    cutoff = days_ago(now, ACTIVE_DAYS)
    name_width = max(len(r["name"]) for r in repos)
    lang_width = max(len(r["language"] or "") for r in repos)

    lines = ["```diff", "@@ repos @@"]
    for r in repos:
        mark = "+" if r["last_commit"] >= cutoff else " "
        left = f"{mark} {r['name']:<{name_width}}  {r['language'] or '':<{lang_width}}"
        lines.append(row(left, clean(r["description"])))

    if commits:
        lines += ["", "@@ commits @@"]
        for c in commits:
            day = datetime.strptime(c["date"][:10], "%Y-%m-%d").strftime("%d %b")
            subject = clean((c["message"].strip().splitlines() or [""])[0])
            lines.append(row(f"+ {day}  {c['repo']:<{name_width}}", subject))

    lines.append("```")
    links = " · ".join(f"[{r['name']}]({r['html_url']})" for r in repos)
    return "\n".join(lines) + "\n\n" + links


def main():
    text = README.read_text(encoding="utf-8")
    pattern = re.compile(re.escape(START) + ".*?" + re.escape(END), re.S)
    if not pattern.search(text):
        raise SystemExit(f"README.md needs the markers {START} and {END}")
    now = datetime.now(timezone.utc)
    repos, commits = load(tagged_repos(), now)
    if not repos:
        raise SystemExit(f"No public repository has the topic {TOPIC}.")
    block = render(repos, commits, now)
    text = pattern.sub(lambda _: f"{START}\n{block}\n{END}", text, count=1)
    README.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
