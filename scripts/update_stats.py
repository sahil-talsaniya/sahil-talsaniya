#!/usr/bin/env python3
"""Fetch GitHub profile statistics and render a minimal Bento dashboard."""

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
        # Allow today to be 0 if yesterday had contributions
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
    all_time_prs = 0
    all_time_issues = 0
    all_time_reviews = 0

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
        "pr_reviews_all_time": all_time_reviews,
        "current_streak": current_streak,
        "best_streak": best_streak,
        "weeks": weeks,
        "languages": sorted_langs,
        "own_repos": [
            r for r in sorted(own_repos, key=lambda r: r["pushedAt"] or "", reverse=True)
            if r["name"].lower() != username.lower()
        ],
        "external_prs": external_prs,
    }


def heatmap_color(count: int, max_count: int) -> str:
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
    updated_label = dt.datetime.now(dt.timezone.utc).strftime("%b %d, %Y")
    header_left = html.escape(f"{stats['name']}  ·  @{stats['login']}")
    header_right = html.escape(f"Joined {stats['created_label']}  ·  Updated {updated_label}")

    kpis = [
        (
            "Contributions",
            str(stats["all_time_contributions"]),
            f"{stats['last_year_contributions']} past year · {stats['current_streak']}d streak",
        ),
        (
            "Pull Requests",
            str(stats["pr_total"]),
            f"{stats['pr_merged']} merged · {stats['pr_open']} open",
        ),
        (
            "Repositories",
            str(stats["public_repos_total"]),
            f"{stats['own_repos_count']} own · {stats['fork_repos_count']} forks",
        ),
        (
            "Followers",
            str(stats["followers"]),
            f"{stats['total_stars']} star · {stats['total_forks']} forks · {stats['following']} following",
        ),
    ]

    kpi_svg = []
    for idx, (label, val, sub) in enumerate(kpis):
        x = 24 + idx * 202
        kpi_svg.append(
            f'<rect x="{x}" y="58" width="188" height="78" rx="8" fill="#161b22" stroke="#262c36"/>'
            f'<text x="{x + 16}" y="81" class="k-label">{html.escape(label)}</text>'
            f'<text x="{x + 16}" y="109" class="k-val">{html.escape(val)}</text>'
            f'<text x="{x + 16}" y="126" class="k-sub">{html.escape(sub)}</text>'
        )

    # 32-week minimal heatmap
    recent_weeks = stats["weeks"][-32:]
    max_day = max(
        (d["contributionCount"] for w in recent_weeks for d in w["contributionDays"]),
        default=1,
    )
    heat_cells = []
    for w_idx, week in enumerate(recent_weeks):
        cx = 44 + w_idx * 14
        for d_idx, day in enumerate(week["contributionDays"]):
            cy = 192 + d_idx * 14
            fill = heatmap_color(day["contributionCount"], max_day)
            heat_cells.append(
                f'<rect x="{cx}" y="{cy}" width="11" height="11" rx="2.5" fill="{fill}"/>'
            )

    legend_colors = ["#1c2128", "#0e4429", "#006d32", "#26a641", "#39d353"]
    legend_cells = []
    for i, c in enumerate(legend_colors):
        lx = 398 + i * 12
        legend_cells.append(
            f'<rect x="{lx}" y="299" width="9" height="9" rx="2" fill="{c}"/>'
        )

    # Language bar & list (omit < 0.1% noise for minimal layout)
    langs = [lang for lang in stats["languages"] if lang["pct"] >= 0.1][:4]
    if not langs:
        langs = stats["languages"][:4]
    bar_x = 546
    bar_y = 194
    bar_w = 254
    segments = []
    cursor = float(bar_x)
    for lang in langs:
        seg_w = (lang["pct"] / 100.0) * bar_w
        if seg_w > 0:
            segments.append(
                f'<rect x="{cursor:.2f}" y="{bar_y}" width="{seg_w:.2f}" height="7" fill="{html.escape(lang["color"])}"/>'
            )
            cursor += seg_w

    lang_rows = []
    for idx, lang in enumerate(langs):
        ly = 228 + idx * 24
        color = html.escape(lang["color"])
        name = html.escape(lang["name"])
        pct = f"{lang['pct']:.1f}%"
        lang_rows.append(
            f'<circle cx="551" cy="{ly - 4}" r="4" fill="{color}"/>'
            f'<text x="563" y="{ly}" class="l-name">{name}</text>'
            f'<text x="800" y="{ly}" text-anchor="end" class="l-pct">{pct}</text>'
        )

    activity_meta = html.escape(
        f"{stats['all_time_commits']} public commits · {stats['issues_total']} issues"
    )
    streak_meta = html.escape(
        f"Current streak {stats['current_streak']}d · Best {stats['best_streak']}d"
    )

    return f"""<svg width="842" height="346" viewBox="0 0 842 346" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Sahil Talsaniya GitHub Dashboard">
  <style>
    .h-left {{ font: 600 13px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #e6edf3; letter-spacing: 0.2px; }}
    .h-right {{ font: 400 11px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #7d8590; }}
    .k-label {{ font: 500 11px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #8b949e; }}
    .k-val {{ font: 700 24px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #f0f6fc; }}
    .k-sub {{ font: 400 10.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #7d8590; }}
    .p-title {{ font: 600 12px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #e6edf3; }}
    .p-meta {{ font: 400 11px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #7d8590; }}
    .l-name {{ font: 500 12px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #c9d1d9; }}
    .l-pct {{ font: 600 12px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #8b949e; }}
  </style>
  <defs>
    <clipPath id="bar-clip">
      <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="7" rx="3.5"/>
    </clipPath>
  </defs>

  <rect x="0.5" y="0.5" width="841" height="345" rx="12" fill="#0d1117" stroke="#21262d"/>

  <text x="24" y="37" class="h-left">{header_left}</text>
  <text x="818" y="37" text-anchor="end" class="h-right">{header_right}</text>

  {"".join(kpi_svg)}

  <rect x="24" y="150" width="490" height="172" rx="8" fill="#161b22" stroke="#262c36"/>
  <text x="44" y="175" class="p-title">Activity</text>
  <text x="494" y="175" text-anchor="end" class="p-meta">{activity_meta}</text>
  {"".join(heat_cells)}
  <text x="44" y="307" class="p-meta">{streak_meta}</text>
  <text x="392" y="307" text-anchor="end" class="p-meta">Less</text>
  {"".join(legend_cells)}
  <text x="494" y="307" text-anchor="end" class="p-meta">More</text>

  <rect x="528" y="150" width="290" height="172" rx="8" fill="#161b22" stroke="#262c36"/>
  <text x="546" y="175" class="p-title">Languages</text>
  <text x="800" y="175" text-anchor="end" class="p-meta">Own public repos</text>
  <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="7" rx="3.5" fill="#21262d"/>
  <g clip-path="url(#bar-clip)">
    {"".join(segments)}
  </g>
  {"".join(lang_rows)}
</svg>
"""


def render_stats_markdown(stats: dict[str, Any]) -> str:
    lines = ["**Open source contributions**", ""]
    for pr in stats["external_prs"][:6]:
        repo_name = pr["repository"]["nameWithOwner"]
        title = pr["title"]
        url = pr["url"]
        state = pr["state"].lower()
        lines.append(f"- [`{repo_name}`]({url}) · {title} *({state})*")

    if not stats["external_prs"]:
        lines.append("- No external pull requests yet.")

    if stats["own_repos"]:
        lines.extend(["", "**Projects**", ""])
        for repo in stats["own_repos"][:5]:
            name = repo["name"]
            url = repo["url"]
            lang = (repo["primaryLanguage"] or {}).get("name") or "Code"
            stars = repo["stargazerCount"]
            forks = repo["forkCount"]
            meta_parts = [lang]
            if stars:
                meta_parts.append(f"{stars} star{'s' if stars != 1 else ''}")
            if forks:
                meta_parts.append(f"{forks} fork{'s' if forks != 1 else ''}")
            lines.append(f"- [{name}]({url}) · {' · '.join(meta_parts)}")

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
    print(f"Updated minimal profile dashboard for {USERNAME}")


if __name__ == "__main__":
    main()
