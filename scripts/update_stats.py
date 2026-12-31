#!/usr/bin/env python3
"""Fetch GitHub profile statistics and update SVG cards and README.md."""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"
README_PATH = ROOT / "README.md"
GRAPHQL_URL = "https://api.github.com/graphql"

USERNAME = os.environ.get("GITHUB_USERNAME", "sahil-talsaniya")


def get_token() -> str:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token.strip()
    result = subprocess.run(
        ["gh", "auth", "token"],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def graphql_request(query: str, variables: dict[str, Any], token: str) -> dict[str, Any]:
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "profile-stats-updater",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "errors" in data:
        raise RuntimeError(f"GraphQL errors: {data['errors']}")
    return data["data"]


BASE_QUERY = """
query($login: String!) {
  user(login: $login) {
    login
    name
    createdAt
    followers { totalCount }
    following { totalCount }
    repositories(first: 100, privacy: PUBLIC, ownerAffiliations: OWNER) {
      totalCount
      nodes {
        name
        description
        url
        isFork
        stargazerCount
        forkCount
        pushedAt
        primaryLanguage { name }
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node { name color }
          }
        }
      }
    }
    contributionsCollection {
      totalCommitContributions
      totalIssueContributions
      totalPullRequestContributions
      totalPullRequestReviewContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
      }
    }
    pullRequests(first: 50, orderBy: {field: CREATED_AT, direction: DESC}) {
      totalCount
      nodes {
        title
        state
        url
        createdAt
        repository { nameWithOwner }
      }
    }
    issues {
      totalCount
    }
  }
}
"""

YEARLY_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      totalIssueContributions
      totalPullRequestContributions
      totalPullRequestReviewContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
      }
    }
  }
}
"""


def collect_stats(username: str, token: str) -> dict[str, Any]:
    base = graphql_request(BASE_QUERY, {"login": username}, token)["user"]
    created_year = int(base["createdAt"][:4])
    current_year = dt.datetime.now(dt.timezone.utc).year

    all_time_contributions = 0
    all_time_commits = 0
    all_time_prs = 0
    all_time_issues = 0
    all_time_reviews = 0
    all_time_restricted = 0

    for year in range(created_year, current_year + 1):
        yr_data = graphql_request(
            YEARLY_QUERY,
            {
                "login": username,
                "from": f"{year}-01-01T00:00:00Z",
                "to": f"{year}-12-31T23:59:59Z",
            },
            token,
        )["user"]["contributionsCollection"]
        all_time_contributions += yr_data["contributionCalendar"]["totalContributions"]
        all_time_commits += yr_data["totalCommitContributions"]
        all_time_prs += yr_data["totalPullRequestContributions"]
        all_time_issues += yr_data["totalIssueContributions"]
        all_time_reviews += yr_data["totalPullRequestReviewContributions"]
        all_time_restricted += yr_data["restrictedContributionsCount"]

    repos = base["repositories"]["nodes"]
    own_repos = [r for r in repos if not r["isFork"]]
    fork_repos = [r for r in repos if r["isFork"]]

    total_stars = sum(r["stargazerCount"] for r in repos)
    total_forks = sum(r["forkCount"] for r in repos)

    lang_totals: dict[str, dict[str, Any]] = {}
    for repo in own_repos:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            color = edge["node"]["color"] or "#70a5fd"
            if name not in lang_totals:
                lang_totals[name] = {"size": 0, "color": color}
            lang_totals[name]["size"] += edge["size"]

    sorted_langs = sorted(
        (
            {"name": k, "size": v["size"], "color": v["color"]}
            for k, v in lang_totals.items()
        ),
        key=lambda item: item["size"],
        reverse=True,
    )
    total_lang_bytes = sum(item["size"] for item in sorted_langs) or 1
    for item in sorted_langs:
        item["pct"] = (item["size"] / total_lang_bytes) * 100.0

    pr_nodes = base["pullRequests"]["nodes"]
    merged_prs = sum(1 for p in pr_nodes if p["state"] == "MERGED")
    open_prs = sum(1 for p in pr_nodes if p["state"] == "OPEN")
    external_prs = [
        p
        for p in pr_nodes
        if not p["repository"]["nameWithOwner"].lower().startswith(f"{username.lower()}/")
    ]

    last_year = base["contributionsCollection"]
    created_date = base["createdAt"][:10]

    return {
        "login": base["login"],
        "name": base["name"] or base["login"],
        "created_date": created_date,
        "followers": base["followers"]["totalCount"],
        "following": base["following"]["totalCount"],
        "public_repos_total": base["repositories"]["totalCount"],
        "own_repos_count": len(own_repos),
        "fork_repos_count": len(fork_repos),
        "total_stars": total_stars,
        "total_forks": total_forks,
        "last_year_contributions": last_year["contributionCalendar"]["totalContributions"],
        "all_time_contributions": all_time_contributions,
        "all_time_commits": all_time_commits,
        "all_time_restricted": all_time_restricted,
        "pr_total": base["pullRequests"]["totalCount"],
        "pr_merged": merged_prs,
        "pr_open": open_prs,
        "issues_total": base["issues"]["totalCount"],
        "pr_reviews_all_time": all_time_reviews,
        "languages": sorted_langs,
        "own_repos": sorted(own_repos, key=lambda r: r["pushedAt"] or "", reverse=True),
        "external_prs": external_prs,
    }


def render_stats_svg(stats: dict[str, Any]) -> str:
    rows = [
        ("Total Contributions (All-Time)", str(stats["all_time_contributions"])),
        ("Contributions (Last 12 Months)", str(stats["last_year_contributions"])),
        ("Public Commit Contributions", str(stats["all_time_commits"])),
        (
            "Pull Requests",
            f"{stats['pr_total']} ({stats['pr_merged']} merged, {stats['pr_open']} open)",
        ),
        ("Issues Opened", str(stats["issues_total"])),
        (
            "Public Repositories",
            f"{stats['public_repos_total']} ({stats['own_repos_count']} own, {stats['fork_repos_count']} forks)",
        ),
        ("Stars Earned / Forks", f"{stats['total_stars']} / {stats['total_forks']}"),
        ("Followers / Following", f"{stats['followers']} / {stats['following']}"),
    ]

    row_svg = []
    start_y = 66
    step_y = 20
    for idx, (label, value) in enumerate(rows):
        y = start_y + idx * step_y
        row_svg.append(
            f'<text x="24" y="{y}" class="label">{html.escape(label)}</text>'
            f'<text x="471" y="{y}" text-anchor="end" class="value">{html.escape(value)}</text>'
        )

    title = html.escape(f"{stats['name']} - GitHub Stats")
    member_since = html.escape(f"Member since {stats['created_date']}")
    rows_joined = "\n  ".join(row_svg)

    return f"""<svg width="495" height="230" viewBox="0 0 495 230" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{title}">
  <style>
    .title {{ font: 600 17px 'Segoe UI', Ubuntu, Sans-Serif; fill: #70a5fd; }}
    .sub {{ font: 400 11px 'Segoe UI', Ubuntu, Sans-Serif; fill: #565f89; }}
    .label {{ font: 500 13px 'Segoe UI', Ubuntu, Sans-Serif; fill: #a9b1d6; }}
    .value {{ font: 700 13px 'Segoe UI', Ubuntu, Sans-Serif; fill: #38bdae; }}
  </style>
  <rect x="0.5" y="0.5" width="494" height="229" rx="6" fill="#1a1b27" stroke="#2f354d"/>
  <text x="24" y="34" class="title">{title}</text>
  <text x="471" y="34" text-anchor="end" class="sub">{member_since}</text>
  <line x1="24" y1="45" x2="471" y2="45" stroke="#2f354d" stroke-width="1"/>
  {rows_joined}
</svg>
"""


def render_langs_svg(stats: dict[str, Any]) -> str:
    langs = stats["languages"][:6]
    bar_width = 372
    bar_x = 24
    bar_y = 60

    segments = []
    cursor_x = float(bar_x)
    for lang in langs:
        seg_w = (lang["pct"] / 100.0) * bar_width
        if seg_w < 1.5 and lang["pct"] > 0:
            seg_w = 1.5
        segments.append(
            f'<rect x="{cursor_x:.2f}" y="{bar_y}" width="{seg_w:.2f}" height="10" fill="{html.escape(lang["color"])}"/>'
        )
        cursor_x += seg_w

    legend_items = []
    for idx, lang in enumerate(langs):
        col = idx % 2
        row = idx // 2
        x = 24 + col * 192
        y = 104 + row * 34
        name = html.escape(lang["name"])
        pct = f"{lang['pct']:.1f}%"
        color = html.escape(lang["color"])
        legend_items.append(
            f'<circle cx="{x + 5}" cy="{y - 4}" r="5" fill="{color}"/>'
            f'<text x="{x + 16}" y="{y}" class="lang">{name}</text>'
            f'<text x="{x + 174}" y="{y}" text-anchor="end" class="pct">{pct}</text>'
        )

    if not langs:
        legend_items.append(
            '<text x="24" y="108" class="lang">No language data yet</text>'
        )

    segments_joined = "\n    ".join(segments)
    legend_joined = "\n  ".join(legend_items)

    return f"""<svg width="420" height="230" viewBox="0 0 420 230" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Top Languages">
  <style>
    .title {{ font: 600 17px 'Segoe UI', Ubuntu, Sans-Serif; fill: #70a5fd; }}
    .sub {{ font: 400 11px 'Segoe UI', Ubuntu, Sans-Serif; fill: #565f89; }}
    .lang {{ font: 500 13px 'Segoe UI', Ubuntu, Sans-Serif; fill: #a9b1d6; }}
    .pct {{ font: 700 13px 'Segoe UI', Ubuntu, Sans-Serif; fill: #bf91f3; }}
  </style>
  <defs>
    <clipPath id="lang-bar-clip">
      <rect x="{bar_x}" y="{bar_y}" width="{bar_width}" height="10" rx="5"/>
    </clipPath>
  </defs>
  <rect x="0.5" y="0.5" width="419" height="229" rx="6" fill="#1a1b27" stroke="#2f354d"/>
  <text x="24" y="34" class="title">Top Languages</text>
  <text x="396" y="34" text-anchor="end" class="sub">Own public repos</text>
  <line x1="24" y1="45" x2="396" y2="45" stroke="#2f354d" stroke-width="1"/>
  <rect x="{bar_x}" y="{bar_y}" width="{bar_width}" height="10" rx="5" fill="#2f354d"/>
  <g clip-path="url(#lang-bar-clip)">
    {segments_joined}
  </g>
  {legend_joined}
</svg>
"""


def render_stats_markdown(stats: dict[str, Any]) -> str:
    updated_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    top_langs_inline = ", ".join(
        f"{lang['name']} ({lang['pct']:.1f}%)" for lang in stats["languages"][:5]
    ) or "N/A"

    lines = [
        "### All GitHub stats",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Contributions (all-time) | {stats['all_time_contributions']} |",
        f"| Contributions (last 12 months) | {stats['last_year_contributions']} |",
        f"| Public commit contributions | {stats['all_time_commits']} |",
        f"| Pull requests | {stats['pr_total']} total ({stats['pr_merged']} merged, {stats['pr_open']} open) |",
        f"| Issues opened | {stats['issues_total']} |",
        f"| Public repositories | {stats['public_repos_total']} ({stats['own_repos_count']} own, {stats['fork_repos_count']} forks) |",
        f"| Total stars / forks | {stats['total_stars']} / {stats['total_forks']} |",
        f"| Followers / following | {stats['followers']} / {stats['following']} |",
        f"| Top languages (own public repos) | {top_langs_inline} |",
        f"| GitHub member since | {stats['created_date']} |",
        "",
        "### Open-source pull requests",
        "",
        "| Repository | Pull request | Status |",
        "| --- | --- | --- |",
    ]

    for pr in stats["external_prs"][:10]:
        repo_name = pr["repository"]["nameWithOwner"]
        title = pr["title"].replace("|", "\\|")
        url = pr["url"]
        state = pr["state"].title()
        lines.append(f"| `{repo_name}` | [{title}]({url}) | {state} |")

    if not stats["external_prs"]:
        lines.append("| - | No external pull requests yet | - |")

    lines.extend(
        [
            "",
            "### Public original repositories",
            "",
            "| Repository | Language | Stars | Forks |",
            "| --- | --- | --- | --- |",
        ]
    )

    for repo in stats["own_repos"]:
        name = repo["name"]
        url = repo["url"]
        lang = (repo["primaryLanguage"] or {}).get("name") or "-"
        stars = repo["stargazerCount"]
        forks = repo["forkCount"]
        lines.append(f"| [{name}]({url}) | {lang} | {stars} | {forks} |")

    lines.extend(
        [
            "",
            f"<sub>Last updated automatically on {updated_at}.</sub>",
        ]
    )
    return "\n".join(lines)


def update_readme(stats_markdown: str) -> None:
    content = README_PATH.read_text(encoding="utf-8")
    pattern = re.compile(
        r"<!-- STATS:START -->.*?<!-- STATS:END -->",
        re.DOTALL,
    )
    replacement = f"<!-- STATS:START -->\n{stats_markdown}\n<!-- STATS:END -->"
    if not pattern.search(content):
        raise RuntimeError("Could not find <!-- STATS:START --> ... <!-- STATS:END --> markers in README.md")
    updated = pattern.sub(replacement, content, count=1)
    README_PATH.write_text(updated, encoding="utf-8")


def main() -> None:
    token = get_token()
    stats = collect_stats(USERNAME, token)
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    (ASSETS_DIR / "github-stats.svg").write_text(render_stats_svg(stats), encoding="utf-8")
    (ASSETS_DIR / "top-langs.svg").write_text(render_langs_svg(stats), encoding="utf-8")
    update_readme(render_stats_markdown(stats))
    print(f"Updated profile stats for {USERNAME}")


if __name__ == "__main__":
    main()
