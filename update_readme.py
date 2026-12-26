"""Rewrites the generated part of README.md from the repositories in repos.txt."""
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

USER = os.environ.get("GITHUB_REPOSITORY_OWNER", "ndavrs")
HERE = Path(__file__).parent
README = HERE / "README.md"
REPO_LIST = HERE / "repos.txt"
START, END = "<!-- repos:start -->", "<!-- repos:end -->"
MAX_COMMITS = 8
ACTIVE_DAYS = 90
MAX_WIDTH = 76


def read_list():
    names = []
    for line in REPO_LIST.read_text(encoding="utf-8").splitlines():
        name = line.split("#")[0].strip()
        if name:
            names.append(name if "/" in name else f"{USER}/{name}")
    return list(dict.fromkeys(names))


def get(path):
    """Returns the parsed response, or None if the repository is missing or empty."""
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


def load(names):
    repos, commits = [], []
    for name in names:
        repo = get(f"repos/{name}")
        if repo is None or repo["private"]:
            print(f"::warning::Skipped {name}: it is private or does not exist")
            continue
        repos.append(repo)
        if repo["owner"]["login"].lower() != USER.lower():
            continue  # someone else's repository: list it, but leave out its commits
        query = f"per_page={MAX_COMMITS * 4}"
        for item in get(f"repos/{repo['full_name']}/commits?{query}") or []:
            if len(item["parents"]) < 2:  # leave out merge commits
                commits.append(
                    {
                        "date": item["commit"]["committer"]["date"],
                        "repo": repo["name"],
                        "message": item["commit"]["message"],
                    }
                )
    repos.sort(key=lambda r: r["pushed_at"] or "", reverse=True)
    commits.sort(key=lambda c: c["date"], reverse=True)
    return repos, commits[:MAX_COMMITS]


def clean(text):
    return " ".join((text or "").replace("`", "'").split())


def row(left, text):
    room = max(MAX_WIDTH - len(left) - 2, 20)
    text = text if len(text) <= room else text[: room - 1].rstrip() + "…"
    return f"{left}  {text}".rstrip()


def render(repos, commits, now):
    cutoff = (now - timedelta(days=ACTIVE_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    name_width = max(len(r["name"]) for r in repos)
    lang_width = max(len(r["language"] or "") for r in repos)

    lines = ["```diff", "@@ repos @@"]
    for r in repos:
        mark = "+" if (r["pushed_at"] or "") >= cutoff else " "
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
    repos, commits = load(read_list())
    if not repos:
        raise SystemExit("No public repositories found. Add their names to repos.txt.")
    block = render(repos, commits, datetime.now(timezone.utc))
    text = pattern.sub(lambda _: f"{START}\n{block}\n{END}", text, count=1)
    README.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()