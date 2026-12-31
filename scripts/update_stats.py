#!/usr/bin/env python3
"""Fetch GitHub profile statistics and render a GitHub-style profile dashboard."""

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
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
    pullRequests(first: 50, orderBy: {field: CREATED_AT, direction: DESC}) {
      totalCount
      nodes {
        number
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


def compute_streaks(weeks: list[dict[str, Any]]) -> tuple[int, int]:
    days = [day for week in weeks for day in week["contributionDays"]]
    days.sort(key=lambda d: d["date"])

    best = 0
    running = 0
    for day in days:
        if day["contributionCount"] > 0:
            running += 1
            best = max(best, running)
        else:
            running = 0

    today_str = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    past_or_today = [d for d in days if d["date"] <= today_str]
    current = 0
    if past_or_today:
        idx = len(past_or_today) - 1
        if past_or_today[idx]["contributionCount"] == 0 and idx > 0:
            idx -= 1
        while idx >= 0 and past_or_today[idx]["contributionCount"] > 0:
            current += 1
            idx -= 1

    return current, best


def collect_stats(username: str, token: str) -> dict[str, Any]:
    base = graphql_request(BASE_QUERY, {"login": username}, token)["user"]
    created_year = int(base["createdAt"][:4])
    current_year = dt.datetime.now(dt.timezone.utc).year

    all_time_contributions = 0
    all_time_commits = 0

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

    repos = base["repositories"]["nodes"]
    own_repos = [r for r in repos if not r["isFork"]]
    fork_repos = [r for r in repos if r["isFork"]]

    total_stars = sum(r["stargazerCount"] for r in repos)
    total_forks = sum(r["forkCount"] for r in repos)

    lang_totals: dict[str, dict[str, Any]] = {}
    for repo in own_repos:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            color = edge["node"]["color"] or "#58a6ff"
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

    calendar = base["contributionsCollection"]["contributionCalendar"]
    weeks = calendar["weeks"]
    current_streak, best_streak = compute_streaks(weeks)
    created_dt = dt.datetime.strptime(base["createdAt"][:10], "%Y-%m-%d")

    return {
        "login": base["login"],
        "name": base["name"] or base["login"],
        "created_label": created_dt.strftime("%b %Y"),
        "followers": base["followers"]["totalCount"],
        "following": base["following"]["totalCount"],
        "public_repos_total": base["repositories"]["totalCount"],
        "own_repos_count": len(own_repos),
        "fork_repos_count": len(fork_repos),
        "total_stars": total_stars,
        "total_forks": total_forks,
        "last_year_contributions": calendar["totalContributions"],
        "all_time_contributions": all_time_contributions,
        "all_time_commits": all_time_commits,
        "pr_total": base["pullRequests"]["totalCount"],
        "pr_merged": merged_prs,
        "pr_open": open_prs,
        "issues_total": base["issues"]["totalCount"],
        "current_streak": current_streak,
        "best_streak": best_streak,
        "weeks": weeks,
        "languages": sorted_langs,
        "own_repos": [
            r
            for r in sorted(own_repos, key=lambda r: r["pushedAt"] or "", reverse=True)
            if r["name"].lower() != username.lower()
        ],
        "external_prs": external_prs,
        "all_prs": pr_nodes,
    }


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def heat_color(count: int, max_count: int) -> str:
    if count <= 0:
        return "#1c2128"
    ratio = count / max(max_count, 1)
    if ratio <= 0.25:
        return "#0e4429"
    if ratio <= 0.50:
        return "#006d32"
    if ratio <= 0.75:
        return "#26a641"
    return "#39d353"


def pr_icon(state: str, x: int, y: int) -> str:
    if state == "MERGED":
        # GitHub git-merge octicon (14x14)
        return (
            f'<g transform="translate({x}, {y})">'
            '<circle cx="3.5" cy="3" r="1.5" stroke="#a371f7" stroke-width="1.3"/>'
            '<circle cx="3.5" cy="11" r="1.5" stroke="#a371f7" stroke-width="1.3"/>'
            '<circle cx="10.5" cy="8.5" r="1.5" stroke="#a371f7" stroke-width="1.3"/>'
            '<path d="M3.5 4.5v5M3.5 4.5c0 2.2 2.2 4 5.5 4" stroke="#a371f7" stroke-width="1.3" stroke-linecap="round"/>'
            "</g>"
        )
    color = "#3fb950" if state == "OPEN" else "#f85149"
    # GitHub git-pull-request octicon (14x14)
    return (
        f'<g transform="translate({x}, {y})">'
        f'<circle cx="3.5" cy="3" r="1.5" stroke="{color}" stroke-width="1.3"/>'
        f'<circle cx="3.5" cy="11" r="1.5" stroke="{color}" stroke-width="1.3"/>'
        f'<circle cx="10.5" cy="10.5" r="1.5" stroke="{color}" stroke-width="1.3"/>'
        f'<path d="M3.5 4.5v5M6.2 3h2.4a1.9 1.9 0 0 1 1.9 1.9V9" stroke="{color}" stroke-width="1.3" stroke-linecap="round"/>'
        "</g>"
    )


def render_dashboard_svg(stats: dict[str, Any]) -> str:
    # 50-week compact contribution grid (6px cells, 3px gap -> 9px step)
    recent_weeks = stats["weeks"][-50:]
    max_day = max(
        (d["contributionCount"] for w in recent_weeks for d in w["contributionDays"]),
        default=1,
    )
    heat_rects = []
    for w_idx, week in enumerate(recent_weeks):
        cx = 42 + w_idx * 9
        for d_idx, day in enumerate(week["contributionDays"]):
            cy = 99 + d_idx * 9
            heat_rects.append(
                f'<rect x="{cx}" y="{cy}" width="6" height="6" rx="1.5" fill="{heat_color(day["contributionCount"], max_day)}"/>'
            )

    # Language bar and inline labels (skip <0.5% noise so inline legend never overflows)
    langs = [l for l in stats["languages"] if l["pct"] >= 0.5][:3]
    if not langs:
        langs = stats["languages"][:2] or [{"name": "Python", "pct": 100.0, "color": "#3572A5"}]

    bar_x, bar_y, bar_w = 556, 99, 262
    lang_segments = []
    cursor = float(bar_x)
    for lang in langs:
        seg_w = (lang["pct"] / 100.0) * bar_w
        if seg_w > 0:
            lang_segments.append(
                f'<rect x="{cursor:.2f}" y="{bar_y}" width="{seg_w:.2f}" height="6" fill="{html.escape(lang["color"])}"/>'
            )
            cursor += seg_w

    lang_legend = []
    lx = 556
    for lang in langs:
        color = html.escape(lang["color"])
        label = f"{lang['name']} {lang['pct']:.1f}%"
        est_w = 18 + len(label) * 6.5 + 10
        if lx + est_w > 822:
            break
        lang_legend.append(
            f'<circle cx="{lx + 4}" cy="121" r="3.5" fill="{color}"/>'
            f'<text x="{lx + 12}" y="125" class="muted">{html.escape(label)}</text>'
        )
        lx += int(est_w)

    # Top original repos compact line
    repo_bits = []
    for repo in stats["own_repos"][:2]:
        bit = repo["name"]
        if repo["stargazerCount"]:
            bit += f" ★{repo['stargazerCount']}"
        elif repo["forkCount"]:
            bit += f" ⑂{repo['forkCount']}"
        repo_bits.append(bit)
    repos_line = html.escape("  ·  ".join(repo_bits) if repo_bits else "No public repos")

    # Pull Request rows (prefer external PRs, fill up to 6)
    pr_list = list(stats["external_prs"])
    if len(pr_list) < 6:
        seen = {p["url"] for p in pr_list}
        for p in stats["all_prs"]:
            if p["url"] not in seen:
                pr_list.append(p)
                seen.add(p["url"])
    pr_rows_data = pr_list[:6]

    pr_rows_svg = []
    for idx, pr in enumerate(pr_rows_data):
        row_y = 228 + idx * 35
        text_y = row_y + 22
        state = pr["state"]
        repo_label = truncate(f"{pr['repository']['nameWithOwner']}#{pr['number']}", 34)
        title_label = truncate(pr["title"], 50)
        date_str = dt.datetime.strptime(pr["createdAt"][:10], "%Y-%m-%d").strftime("%b %d")

        if state == "MERGED":
            pill_bg = "#2b2042"
            pill_stroke = "#6e40c9"
            pill_fg = "#d2a8ff"
            pill_text = "Merged"
        elif state == "OPEN":
            pill_bg = "#132a1d"
            pill_stroke = "#238636"
            pill_fg = "#56d364"
            pill_text = "Open"
        else:
            pill_bg = "#2d1619"
            pill_stroke = "#da3633"
            pill_fg = "#ff7b72"
            pill_text = state.title()

        divider = (
            f'<line x1="42" y1="{row_y}" x2="818" y2="{row_y}" stroke="#21262d" stroke-width="1"/>'
            if idx > 0
            else ""
        )

        pr_rows_svg.append(
            f"{divider}"
            f"{pr_icon(state, 42, row_y + 11)}"
            f'<text x="64" y="{text_y}" class="pr-repo">{html.escape(repo_label)}</text>'
            f'<text x="322" y="{text_y}" class="pr-title">{html.escape(title_label)}</text>'
            f'<text x="744" y="{text_y}" text-anchor="end" class="pr-date">{html.escape(date_str)}</text>'
            f'<rect x="758" y="{row_y + 8}" width="58" height="19" rx="9.5" fill="{pill_bg}" stroke="{pill_stroke}" stroke-width="0.8"/>'
            f'<text x="787" y="{row_y + 21}" text-anchor="middle" fill="{pill_fg}" class="pill">{pill_text}</text>'
        )

    header_right = html.escape(
        f"{stats['all_time_contributions']} contributions  ·  {stats['public_repos_total']} repos  ·  {stats['followers']} followers  ·  joined {stats['created_label']}"
    )
    activity_right = html.escape(
        f"{stats['all_time_commits']} commits  ·  {stats['current_streak']}d streak  ·  {stats['last_year_contributions']} in 12m"
    )
    lang_right = html.escape(
        f"{stats['total_stars']} star  ·  {stats['total_forks']} forks"
    )

    return f"""<svg width="860" height="462" viewBox="0 0 860 462" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Sahil Talsaniya GitHub Stats and Pull Requests">
  <style>
    .h-login {{ font: 600 14.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #e6edf3; }}
    .h-name {{ font: 400 13px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #8b949e; }}
    .h-meta {{ font: 400 11.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #8b949e; }}
    .sec-title {{ font: 600 12.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #e6edf3; }}
    .muted {{ font: 400 11.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #8b949e; }}
    .subtle {{ font: 400 11px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #6e7681; }}
    .repo-list {{ font: 500 11.5px ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace; fill: #c9d1d9; }}
    .pr-repo {{ font: 500 11.5px ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace; fill: #8b949e; }}
    .pr-title {{ font: 400 12px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #e6edf3; }}
    .pr-date {{ font: 400 11px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #6e7681; }}
    .pill {{ font: 600 10.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; }}
  </style>
  <defs>
    <clipPath id="lang-clip">
      <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="6" rx="3"/>
    </clipPath>
  </defs>

  <rect x="0.5" y="0.5" width="859" height="461" rx="10" fill="#0d1117" stroke="#30363d"/>

  <!-- Header -->
  <text x="24" y="36"><tspan class="h-login">{html.escape(stats['login'])}</tspan><tspan class="h-name">  /  {html.escape(stats['name'])}</tspan></text>
  <text x="836" y="36" text-anchor="end" class="h-meta">{header_right}</text>

  <!-- Activity Panel -->
  <rect x="24" y="56" width="500" height="118" rx="8" fill="#161b22" stroke="#21262d"/>
  <text x="42" y="80" class="sec-title">Activity</text>
  <text x="506" y="80" text-anchor="end" class="muted">{activity_right}</text>
  {"".join(heat_rects)}

  <!-- Languages & Repos Panel -->
  <rect x="538" y="56" width="298" height="118" rx="8" fill="#161b22" stroke="#21262d"/>
  <text x="556" y="80" class="sec-title">Languages</text>
  <text x="818" y="80" text-anchor="end" class="muted">{lang_right}</text>
  <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="6" rx="3" fill="#21262d"/>
  <g clip-path="url(#lang-clip)">
    {"".join(lang_segments)}
  </g>
  {"".join(lang_legend)}
  <text x="556" y="152" class="subtle">Repos</text>
  <text x="596" y="152" class="repo-list">{repos_line}</text>

  <!-- Pull Requests Panel -->
  <rect x="24" y="188" width="812" height="250" rx="8" fill="#161b22" stroke="#21262d"/>
  <text x="42" y="213" class="sec-title">Pull Requests</text>
  <text x="816" y="213" text-anchor="end" class="muted">
    <tspan fill="#e6edf3" font-weight="600">{stats['pr_total']}</tspan>
    <tspan> total  ·  </tspan>
    <tspan fill="#d2a8ff" font-weight="600">{stats['pr_merged']}</tspan>
    <tspan> merged  ·  </tspan>
    <tspan fill="#56d364" font-weight="600">{stats['pr_open']}</tspan>
    <tspan> open</tspan>
  </text>
  <line x1="24" y1="227" x2="836" y2="227" stroke="#21262d" stroke-width="1"/>
  {"".join(pr_rows_svg)}
</svg>
"""


def render_stats_markdown(stats: dict[str, Any]) -> str:
    pr_links = []
    for pr in stats["external_prs"][:6]:
        repo = pr["repository"]["nameWithOwner"]
        num = pr["number"]
        url = pr["url"]
        pr_links.append(f"[{repo}#{num}]({url})")

    repo_links = [
        f"[{r['name']}]({r['url']})" for r in stats["own_repos"][:5]
    ]

    lines = ["<details>", "<summary>Quick links</summary>", ""]
    if pr_links:
        lines.append("**Pull requests:** " + " · ".join(pr_links))
        lines.append("")
    if repo_links:
        lines.append("**Repositories:** " + " · ".join(repo_links))
        lines.append("")
    lines.append("</details>")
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
    (ASSETS_DIR / "profile-dashboard.svg").write_text(
        render_dashboard_svg(stats), encoding="utf-8"
    )
    update_readme(render_stats_markdown(stats))
    print(f"Updated PR-focused profile dashboard for {USERNAME}")


if __name__ == "__main__":
    main()
