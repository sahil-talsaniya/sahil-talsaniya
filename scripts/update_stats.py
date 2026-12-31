#!/usr/bin/env python3
"""Fetch GitHub profile statistics and render a smooth Bento dashboard."""

from __future__ import annotations

import datetime as dt
import html
import json
import math
import os
import re
import subprocess
import urllib.request
from collections import OrderedDict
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
        if past_or_today[idx]["contributionCount"] == 0 and idx > 0:
            idx -= 1
        while idx >= 0 and past_or_today[idx]["contributionCount"] > 0:
            current += 1
            idx -= 1

    return current, best


def aggregate_monthly(weeks: list[dict[str, Any]]) -> list[tuple[str, int]]:
    days = [day for week in weeks for day in week["contributionDays"]]
    today = dt.datetime.now(dt.timezone.utc).date()
    months: OrderedDict[str, int] = OrderedDict()

    # Build the last 12 calendar months ending with current month
    year, month = today.year, today.month
    keys = []
    for _ in range(12):
        keys.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    for key in reversed(keys):
        months[key] = 0

    for day in days:
        ym = day["date"][:7]
        if ym in months:
            months[ym] += day["contributionCount"]

    result = []
    for ym, total in months.items():
        label = dt.datetime.strptime(ym, "%Y-%m").strftime("%b")
        result.append((label, total))
    return result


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
            color = edge["node"]["color"] or "#38bdf8"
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
    monthly = aggregate_monthly(weeks)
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
        "monthly": monthly,
        "languages": sorted_langs,
        "own_repos": [
            r
            for r in sorted(own_repos, key=lambda r: r["pushedAt"] or "", reverse=True)
            if r["name"].lower() != username.lower()
        ],
        "external_prs": external_prs,
    }


def render_kpi_cards(stats: dict[str, Any]) -> str:
    # Crisp 14px SVG icons inside tinted icon badges
    icons = [
        # Activity pulse
        (
            "#34d399",
            "rgba(52, 211, 153, 0.12)",
            '<path d="M1 7h2.5l1.7-4.5 3.1 9 2-4.5H13" stroke="#34d399" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>',
        ),
        # Pull request
        (
            "#38bdf8",
            "rgba(56, 189, 248, 0.12)",
            '<circle cx="4" cy="3.5" r="1.6" stroke="#38bdf8" stroke-width="1.4"/><circle cx="4" cy="11.5" r="1.6" stroke="#38bdf8" stroke-width="1.4"/><circle cx="10.5" cy="10.5" r="1.6" stroke="#38bdf8" stroke-width="1.4"/><path d="M4 5.2v4.6M6.2 3.5h2.4a1.9 1.9 0 0 1 1.9 1.9v3.4" stroke="#38bdf8" stroke-width="1.4" stroke-linecap="round"/>',
        ),
        # Repository
        (
            "#a78bfa",
            "rgba(167, 139, 250, 0.12)",
            '<path d="M2.5 2.5h8.2a1.3 1.3 0 0 1 1.3 1.3v7.4a1.3 1.3 0 0 1-1.3 1.3H2.5V2.5Z" stroke="#a78bfa" stroke-width="1.4"/><path d="M2.5 9.8h9.5" stroke="#a78bfa" stroke-width="1.4"/>',
        ),
        # Community / Star
        (
            "#fbbf24",
            "rgba(251, 191, 36, 0.12)",
            '<path d="M7 1.8l1.6 3.3 3.6.5-2.6 2.5.6 3.6L7 10l-3.2 1.7.6-3.6L1.8 5.6l3.6-.5L7 1.8Z" stroke="#fbbf24" stroke-width="1.4" stroke-linejoin="round"/>',
        ),
    ]

    cards = [
        (
            "Contributions",
            str(stats["all_time_contributions"]),
            f"{stats['last_year_contributions']} in last 12 months",
        ),
        (
            "Pull Requests",
            str(stats["pr_total"]),
            f"{stats['pr_merged']} merged · {stats['pr_open']} open",
        ),
        (
            "Public Repos",
            str(stats["public_repos_total"]),
            f"{stats['own_repos_count']} original · {stats['fork_repos_count']} forks",
        ),
        (
            "Network",
            f"{stats['followers']}",
            f"{stats['total_stars']} star · {stats['total_forks']} forks · {stats['following']} following",
        ),
    ]

    out = []
    for idx, (label, value, sub) in enumerate(cards):
        x = 24 + idx * 212
        y = 74
        accent, badge_bg, icon_svg = icons[idx]
        out.append(
            f'<rect x="{x}" y="{y}" width="196" height="92" rx="11" fill="url(#card-grad)" stroke="url(#border-grad)"/>'
            f'<rect x="{x + 16}" y="{y + 15}" width="24" height="24" rx="7" fill="{badge_bg}"/>'
            f'<g transform="translate({x + 21}, {y + 20})">{icon_svg}</g>'
            f'<text x="{x + 48}" y="{y + 31}" class="k-label">{html.escape(label)}</text>'
            f'<text x="{x + 16}" y="{y + 66}" class="k-val">{html.escape(value)}</text>'
            f'<text x="{x + 16}" y="{y + 82}" class="k-sub">{html.escape(sub)}</text>'
        )
    return "\n  ".join(out)


def render_velocity_chart(monthly: list[tuple[str, int]]) -> tuple[str, str, str]:
    x0, x1 = 48.0, 514.0
    base_y = 296.0
    top_y = 228.0
    max_val = max((v for _, v in monthly), default=1)
    max_val = max(max_val, 1)

    step = (x1 - x0) / max(len(monthly) - 1, 1)
    pts = []
    for i, (label, val) in enumerate(monthly):
        px = x0 + i * step
        py = base_y - (val / max_val) * (base_y - top_y)
        pts.append((px, py, label, val))

    # Smooth horizontal-tangent cubic Bezier spline
    line_parts = [f"M {pts[0][0]:.2f} {pts[0][1]:.2f}"]
    for i in range(len(pts) - 1):
        x_a, y_a, _, _ = pts[i]
        x_b, y_b, _, _ = pts[i + 1]
        dx = (x_b - x_a) * 0.45
        line_parts.append(
            f"C {x_a + dx:.2f} {y_a:.2f}, {x_b - dx:.2f} {y_b:.2f}, {x_b:.2f} {y_b:.2f}"
        )
    line_d = " ".join(line_parts)
    area_d = f"{line_d} L {pts[-1][0]:.2f} {base_y:.2f} L {pts[0][0]:.2f} {base_y:.2f} Z"

    dots_and_labels = []
    peak_idx = max(range(len(pts)), key=lambda i: pts[i][3])
    for i, (px, py, label, val) in enumerate(pts):
        dots_and_labels.append(
            f'<text x="{px:.2f}" y="314" text-anchor="middle" class="axis">{html.escape(label)}</text>'
        )
        if val > 0:
            r = "4" if i == peak_idx else "2.8"
            fill = "#38bdf8" if i == peak_idx else "#34d399"
            dots_and_labels.append(
                f'<circle cx="{px:.2f}" cy="{py:.2f}" r="{r}" fill="{fill}" stroke="#0f1522" stroke-width="1.5"/>'
            )
            if i == peak_idx:
                label_anchor = "end" if i >= len(pts) - 2 else "middle"
                lx = px - 6 if label_anchor == "end" else px
                dots_and_labels.append(
                    f'<text x="{lx:.2f}" y="{py - 9:.2f}" text-anchor="{label_anchor}" class="peak">{val}</text>'
                )

    return line_d, area_d, "\n  ".join(dots_and_labels)


def render_donut_and_langs(stats: dict[str, Any]) -> tuple[str, str, str]:
    langs = [l for l in stats["languages"] if l["pct"] >= 0.1][:3]
    if not langs:
        langs = [{"name": "Python", "pct": 100.0, "color": "#3572A5"}]

    cx, cy, r = 620.0, 290.0, 40.0
    circ = 2.0 * math.pi * r
    segments = []
    offset = 0.0
    for lang in langs:
        seg_len = (lang["pct"] / 100.0) * circ
        if seg_len < 1.5 and lang["pct"] > 0:
            seg_len = 1.5
        color = html.escape(lang["color"])
        segments.append(
            f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{color}" '
            f'stroke-width="9" stroke-dasharray="{seg_len:.2f} {circ:.2f}" '
            f'stroke-dashoffset="{-offset:.2f}" transform="rotate(-90 {cx} {cy})"/>'
        )
        offset += seg_len

    top = langs[0]
    center_label = (
        f'<text x="{cx}" y="{cy - 2}" text-anchor="middle" class="donut-val">{top["pct"]:.1f}%</text>'
        f'<text x="{cx}" y="{cy + 14}" text-anchor="middle" class="donut-sub">{html.escape(top["name"])}</text>'
    )

    bars = []
    bar_w = 148.0
    for idx, lang in enumerate(langs):
        ly = 250 + idx * 38
        fill_w = max((lang["pct"] / 100.0) * bar_w, 2.0)
        color = html.escape(lang["color"])
        name = html.escape(lang["name"])
        pct = f"{lang['pct']:.1f}%"
        bars.append(
            f'<circle cx="689" cy="{ly - 4}" r="3.5" fill="{color}"/>'
            f'<text x="699" y="{ly}" class="l-name">{name}</text>'
            f'<text x="832" y="{ly}" text-anchor="end" class="l-pct">{pct}</text>'
            f'<rect x="685" y="{ly + 8}" width="{bar_w}" height="4" rx="2" fill="#1e293b"/>'
            f'<rect x="685" y="{ly + 8}" width="{fill_w:.2f}" height="4" rx="2" fill="{color}"/>'
        )

    return "\n  ".join(segments), center_label, "\n  ".join(bars)


def render_dashboard_svg(stats: dict[str, Any]) -> str:
    updated_label = dt.datetime.now(dt.timezone.utc).strftime("%b %d, %Y")
    kpi_cards = render_kpi_cards(stats)
    line_d, area_d, chart_points = render_velocity_chart(stats["monthly"])
    donut_segs, donut_center, lang_bars = render_donut_and_langs(stats)

    header_right = html.escape(
        f"Active · {stats['current_streak']}d streak  ·  Joined {stats['created_label']}  ·  Updated {updated_label}"
    )
    velocity_meta = html.escape(f"{stats['last_year_contributions']} contributions (12m)")

    return f"""<svg width="880" height="404" viewBox="0 0 880 404" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Sahil Talsaniya GitHub Dashboard">
  <style>
    .h-name {{ font: 600 15px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #f8fafc; letter-spacing: -0.2px; }}
    .h-handle {{ font: 400 12px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #64748b; }}
    .h-right {{ font: 400 11.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #94a3b8; }}
    .k-label {{ font: 500 11.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #94a3b8; }}
    .k-val {{ font: 700 25px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #f8fafc; letter-spacing: -0.5px; }}
    .k-sub {{ font: 400 11px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #64748b; }}
    .p-title {{ font: 600 13px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #f1f5f9; }}
    .p-meta {{ font: 400 11px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #64748b; }}
    .axis {{ font: 400 10px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #64748b; }}
    .peak {{ font: 600 10.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #38bdf8; }}
    .foot-num {{ font: 600 11.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #e2e8f0; }}
    .foot-lbl {{ font: 400 11.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #64748b; }}
    .donut-val {{ font: 700 16px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #f8fafc; }}
    .donut-sub {{ font: 500 10.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #94a3b8; }}
    .l-name {{ font: 500 12px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #e2e8f0; }}
    .l-pct {{ font: 600 11.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #94a3b8; }}
  </style>
  <defs>
    <linearGradient id="bg-grad" x1="0" y1="0" x2="880" y2="404" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#0b101b"/>
      <stop offset="100%" stop-color="#0f172a"/>
    </linearGradient>
    <radialGradient id="ambient-glow" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(140 20) rotate(28) scale(480 220)">
      <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.12"/>
      <stop offset="55%" stop-color="#6366f1" stop-opacity="0.05"/>
      <stop offset="100%" stop-color="#0b101b" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="card-grad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#151e30" stop-opacity="0.92"/>
      <stop offset="100%" stop-color="#101726" stop-opacity="0.96"/>
    </linearGradient>
    <linearGradient id="border-grad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#334155" stop-opacity="0.75"/>
      <stop offset="100%" stop-color="#1e293b" stop-opacity="0.75"/>
    </linearGradient>
    <linearGradient id="line-grad" x1="48" y1="0" x2="514" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#34d399"/>
      <stop offset="100%" stop-color="#38bdf8"/>
    </linearGradient>
    <linearGradient id="area-grad" x1="0" y1="220" x2="0" y2="296" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.28"/>
      <stop offset="100%" stop-color="#34d399" stop-opacity="0.01"/>
    </linearGradient>
    <linearGradient id="divider-grad" x1="24" y1="0" x2="856" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.35"/>
      <stop offset="50%" stop-color="#334155" stop-opacity="0.5"/>
      <stop offset="100%" stop-color="#334155" stop-opacity="0.1"/>
    </linearGradient>
  </defs>

  <!-- Canvas -->
  <rect x="0.5" y="0.5" width="879" height="403" rx="14" fill="url(#bg-grad)" stroke="#1e293b"/>
  <rect x="0.5" y="0.5" width="879" height="403" rx="14" fill="url(#ambient-glow)"/>

  <!-- Header -->
  <circle cx="31" cy="34" r="4" fill="#34d399"/>
  <text x="44" y="39"><tspan class="h-name">{html.escape(stats['name'])}</tspan><tspan class="h-handle">  @{html.escape(stats['login'])}</tspan></text>
  <text x="856" y="39" text-anchor="end" class="h-right">{header_right}</text>
  <line x1="24" y1="57" x2="856" y2="57" stroke="url(#divider-grad)" stroke-width="1"/>

  <!-- KPI Row -->
  {kpi_cards}

  <!-- Velocity Panel -->
  <rect x="24" y="182" width="516" height="198" rx="11" fill="url(#card-grad)" stroke="url(#border-grad)"/>
  <text x="44" y="208" class="p-title">Contribution Velocity</text>
  <text x="520" y="208" text-anchor="end" class="p-meta">{velocity_meta}</text>

  <line x1="44" y1="228" x2="520" y2="228" stroke="#1e293b" stroke-dasharray="3 3"/>
  <line x1="44" y1="262" x2="520" y2="262" stroke="#1e293b" stroke-dasharray="3 3"/>
  <line x1="44" y1="296" x2="520" y2="296" stroke="#1e293b"/>

  <path d="{area_d}" fill="url(#area-grad)"/>
  <path d="{line_d}" stroke="url(#line-grad)" stroke-width="2.4" stroke-linecap="round" fill="none"/>
  {chart_points}

  <line x1="44" y1="332" x2="520" y2="332" stroke="#1e293b"/>
  <text x="44" y="357">
    <tspan class="foot-num">{stats['all_time_commits']}</tspan>
    <tspan class="foot-lbl"> public commits   ·   </tspan>
    <tspan class="foot-num">{stats['current_streak']}d</tspan>
    <tspan class="foot-lbl"> current streak   ·   </tspan>
    <tspan class="foot-num">{stats['best_streak']}d</tspan>
    <tspan class="foot-lbl"> best   ·   </tspan>
    <tspan class="foot-num">{stats['issues_total']}</tspan>
    <tspan class="foot-lbl"> issues</tspan>
  </text>

  <!-- Language Panel -->
  <rect x="556" y="182" width="300" height="198" rx="11" fill="url(#card-grad)" stroke="url(#border-grad)"/>
  <text x="576" y="208" class="p-title">Language Mix</text>
  <text x="836" y="208" text-anchor="end" class="p-meta">Own public repos</text>

  <circle cx="620" cy="290" r="40" fill="none" stroke="#1e293b" stroke-width="9"/>
  {donut_segs}
  {donut_center}
  {lang_bars}
</svg>
"""


def render_stats_markdown(stats: dict[str, Any]) -> str:
    lines = ["**Recent open source**", ""]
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
    print(f"Updated smooth dashboard for {USERNAME}")


if __name__ == "__main__":
    main()
