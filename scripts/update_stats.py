#!/usr/bin/env python3
"""Fetch GitHub profile statistics and render a compact GitHub-style dashboard."""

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
        state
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
    closed_prs = sum(1 for p in pr_nodes if p["state"] == "CLOSED")
    pr_repos_count = len({p["repository"]["nameWithOwner"] for p in pr_nodes})

    calendar = base["contributionsCollection"]["contributionCalendar"]
    weeks = calendar["weeks"]
    current_streak, best_streak = compute_streaks(weeks)
    created_dt = dt.datetime.strptime(base["createdAt"][:10], "%Y-%m-%d")

    return {
        "login": base["login"],
        "name": base["name"] or base["login"],
        "created_label": created_dt.strftime("%b %Y"),
        "followers": base["followers"]["totalCount"],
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
        "pr_closed": closed_prs,
        "pr_repos_count": pr_repos_count,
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
    }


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


def render_dashboard_svg(stats: dict[str, Any]) -> str:
    # 50-week compact contribution grid (6px squares, 3px gap -> 9px pitch)
    recent_weeks = stats["weeks"][-50:]
    max_day = max(
        (d["contributionCount"] for w in recent_weeks for d in w["contributionDays"]),
        default=1,
    )
    heat_rects = []
    for w_idx, week in enumerate(recent_weeks):
        cx = 46 + w_idx * 9
        for d_idx, day in enumerate(week["contributionDays"]):
            cy = 102 + d_idx * 9
            heat_rects.append(
                f'<rect x="{cx}" y="{cy}" width="6" height="6" rx="1.5" fill="{heat_color(day["contributionCount"], max_day)}"/>'
            )

    legend_colors = ["#1c2128", "#0e4429", "#006d32", "#26a641", "#39d353"]
    legend_cells = [
        f'<rect x="{416 + i * 11}" y="187" width="7" height="7" rx="1.5" fill="{c}"/>'
        for i, c in enumerate(legend_colors)
    ]

    # PR summary bar
    pr_bar_x, pr_bar_y, pr_bar_w = 548, 92, 250
    pr_denom = max(stats["pr_total"], 1)
    merged_w = (stats["pr_merged"] / pr_denom) * pr_bar_w
    open_w = (stats["pr_open"] / pr_denom) * pr_bar_w
    closed_w = (stats["pr_closed"] / pr_denom) * pr_bar_w

    pr_segments = []
    pr_cursor = float(pr_bar_x)
    for seg_w, color in (
        (merged_w, "#a371f7"),
        (open_w, "#3fb950"),
        (closed_w, "#f85149"),
    ):
        if seg_w > 0:
            pr_segments.append(
                f'<rect x="{pr_cursor:.2f}" y="{pr_bar_y}" width="{seg_w:.2f}" height="6" fill="{color}"/>'
            )
            pr_cursor += seg_w

    # Language bar & legend
    langs = [l for l in stats["languages"] if l["pct"] >= 0.5][:3]
    if not langs:
        langs = stats["languages"][:2] or [{"name": "Python", "pct": 100.0, "color": "#3572A5"}]

    lang_bar_x, lang_bar_y, lang_bar_w = 548, 176, 250
    lang_segments = []
    cursor = float(lang_bar_x)
    for lang in langs:
        seg_w = (lang["pct"] / 100.0) * lang_bar_w
        if seg_w > 0:
            lang_segments.append(
                f'<rect x="{cursor:.2f}" y="{lang_bar_y}" width="{seg_w:.2f}" height="6" fill="{html.escape(lang["color"])}"/>'
            )
            cursor += seg_w

    lang_legend = []
    lx = 548
    for lang in langs:
        color = html.escape(lang["color"])
        label = f"{lang['name']} {lang['pct']:.1f}%"
        est_w = 18 + len(label) * 6.5 + 10
        if lx + est_w > 802:
            break
        lang_legend.append(
            f'<circle cx="{lx + 4}" cy="197" r="3.5" fill="{color}"/>'
            f'<text x="{lx + 12}" y="201" class="muted">{html.escape(label)}</text>'
        )
        lx += int(est_w)

    header_right = html.escape(
        f"{stats['all_time_contributions']} contributions  ·  {stats['public_repos_total']} repos  ·  {stats['followers']} followers  ·  joined {stats['created_label']}"
    )
    activity_right = html.escape(
        f"{stats['all_time_commits']} commits  ·  {stats['last_year_contributions']} in 12m"
    )
    streak_left = html.escape(
        f"Streak {stats['current_streak']}d (best {stats['best_streak']}d)  ·  {stats['issues_total']} issues"
    )
    lang_right = html.escape(
        f"{stats['total_stars']} star  ·  {stats['total_forks']} forks"
    )

    return f"""<svg width="840" height="236" viewBox="0 0 840 236" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Sahil Talsaniya GitHub Stats">
  <style>
    .h-login {{ font: 600 14.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #e6edf3; }}
    .h-name {{ font: 400 13px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #8b949e; }}
    .h-meta {{ font: 400 11.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #8b949e; }}
    .sec-title {{ font: 600 12.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #e6edf3; }}
    .muted {{ font: 400 11.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #8b949e; }}
    .subtle {{ font: 400 11px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #6e7681; }}
  </style>
  <defs>
    <clipPath id="pr-clip">
      <rect x="{pr_bar_x}" y="{pr_bar_y}" width="{pr_bar_w}" height="6" rx="3"/>
    </clipPath>
    <clipPath id="lang-clip">
      <rect x="{lang_bar_x}" y="{lang_bar_y}" width="{lang_bar_w}" height="6" rx="3"/>
    </clipPath>
  </defs>

  <rect x="0.5" y="0.5" width="839" height="235" rx="10" fill="#0d1117" stroke="#30363d"/>

  <!-- Header -->
  <text x="24" y="36"><tspan class="h-login">{html.escape(stats['login'])}</tspan><tspan class="h-name">  /  {html.escape(stats['name'])}</tspan></text>
  <text x="816" y="36" text-anchor="end" class="h-meta">{header_right}</text>

  <!-- Activity Panel -->
  <rect x="24" y="58" width="492" height="156" rx="8" fill="#161b22" stroke="#21262d"/>
  <text x="46" y="81" class="sec-title">Activity</text>
  <text x="494" y="81" text-anchor="end" class="muted">{activity_right}</text>
  {"".join(heat_rects)}
  <text x="46" y="194" class="subtle">{streak_left}</text>
  <text x="410" y="194" text-anchor="end" class="subtle">Less</text>
  {"".join(legend_cells)}
  <text x="494" y="194" text-anchor="end" class="subtle">More</text>

  <!-- Pull Requests Summary Panel -->
  <rect x="530" y="58" width="286" height="72" rx="8" fill="#161b22" stroke="#21262d"/>
  <text x="548" y="81" class="sec-title">Pull Requests</text>
  <text x="798" y="81" text-anchor="end" class="muted"><tspan fill="#e6edf3" font-weight="600">{stats['pr_total']}</tspan> total</text>
  <rect x="{pr_bar_x}" y="{pr_bar_y}" width="{pr_bar_w}" height="6" rx="3" fill="#21262d"/>
  <g clip-path="url(#pr-clip)">
    {"".join(pr_segments)}
  </g>
  <circle cx="552" cy="113" r="3.5" fill="#a371f7"/>
  <text x="560" y="117" class="muted">{stats['pr_merged']} merged</text>
  <circle cx="634" cy="113" r="3.5" fill="#3fb950"/>
  <text x="642" y="117" class="muted">{stats['pr_open']} open</text>
  <text x="798" y="117" text-anchor="end" class="subtle">{stats['pr_repos_count']} repos</text>

  <!-- Languages Panel -->
  <rect x="530" y="142" width="286" height="72" rx="8" fill="#161b22" stroke="#21262d"/>
  <text x="548" y="165" class="sec-title">Languages</text>
  <text x="798" y="165" text-anchor="end" class="muted">{lang_right}</text>
  <rect x="{lang_bar_x}" y="{lang_bar_y}" width="{lang_bar_w}" height="6" rx="3" fill="#21262d"/>
  <g clip-path="url(#lang-clip)">
    {"".join(lang_segments)}
  </g>
  {"".join(lang_legend)}
</svg>
"""


def render_stats_markdown(stats: dict[str, Any]) -> str:
    repo_links = [
        f"[{r['name']}]({r['url']})" for r in stats["own_repos"][:5]
    ]
    if not repo_links:
        return ""
    return "**Repositories:** " + " · ".join(repo_links)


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
    print(f"Updated PR-summary dashboard for {USERNAME}")


if __name__ == "__main__":
    main()
