"""Modular SVG card components using GitHub dark theme tokens."""

from __future__ import annotations

import datetime as dt
import html
from typing import Any

THEME = {
    "bg": "#0d1117",
    "surface": "#161b22",
    "border": "#30363d",
    "track": "#21262d",
    "text": "#e6edf3",
    "muted": "#8b949e",
    "subtle": "#6e7681",
    "merged": "#a371f7",
    "open": "#3fb950",
    "closed": "#f85149",
}

FONT_STACK = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"


def _heat_color(count: int, max_count: int) -> str:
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


def _svg_wrapper(width: int, height: int, label: str, body: str, defs: str = "") -> str:
    defs_block = f"<defs>{defs}</defs>" if defs else ""
    return f"""<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{html.escape(label)}">
  <style>
    .title {{ font: 600 13px {FONT_STACK}; fill: {THEME['text']}; }}
    .login {{ font: 600 14.5px {FONT_STACK}; fill: {THEME['text']}; }}
    .name {{ font: 400 13px {FONT_STACK}; fill: {THEME['muted']}; }}
    .muted {{ font: 400 11.5px {FONT_STACK}; fill: {THEME['muted']}; }}
    .subtle {{ font: 400 11px {FONT_STACK}; fill: {THEME['subtle']}; }}
    .axis {{ font: 400 10px {FONT_STACK}; fill: {THEME['subtle']}; }}
  </style>
  {defs_block}
  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8" fill="{THEME['surface']}" stroke="{THEME['border']}"/>
  {body}
</svg>
"""


def render_overview_card(stats: dict[str, Any]) -> str:
    """Render the top profile overview component."""
    meta = html.escape(
        f"{stats['all_time_contributions']} contributions  ·  "
        f"{stats['all_time_commits']} commits  ·  "
        f"{stats['public_repos_total']} repos  ·  "
        f"{stats['followers']} followers  ·  "
        f"joined {stats['created_label']}"
    )
    body = (
        f'<text x="20" y="34"><tspan class="login">{html.escape(stats["login"])}</tspan>'
        f'<tspan class="name">  /  {html.escape(stats["name"])}</tspan></text>'
        f'<text x="816" y="34" text-anchor="end" class="muted">{meta}</text>'
    )
    return _svg_wrapper(836, 56, f"{stats['login']} GitHub Overview", body)


def render_activity_card(stats: dict[str, Any]) -> str:
    """Render the 52-week contribution heatmap component."""
    recent_weeks = stats["weeks"][-52:]
    max_day = max(
        (d["contributionCount"] for w in recent_weeks for d in w["contributionDays"]),
        default=1,
    )

    month_labels: list[str] = []
    cells: list[str] = []
    last_month = None
    last_label_col = -4

    for w_idx, week in enumerate(recent_weeks):
        cx = 30 + w_idx * 15
        first_day = week["contributionDays"][0]["date"]
        month = first_day[:7]
        if month != last_month and (w_idx - last_label_col) >= 3:
            m_name = dt.datetime.strptime(first_day, "%Y-%m-%d").strftime("%b")
            month_labels.append(
                f'<text x="{cx}" y="46" class="axis">{html.escape(m_name)}</text>'
            )
            last_label_col = w_idx
        last_month = month

        for d_idx, day in enumerate(week["contributionDays"]):
            cy = 55 + d_idx * 15
            fill = _heat_color(day["contributionCount"], max_day)
            cells.append(
                f'<rect x="{cx}" y="{cy}" width="11" height="11" rx="2.5" fill="{fill}"/>'
            )

    legend_colors = ["#1c2128", "#0e4429", "#006d32", "#26a641", "#39d353"]
    legend = [
        f'<rect x="{702 + i * 13}" y="167" width="9" height="9" rx="2" fill="{c}"/>'
        for i, c in enumerate(legend_colors)
    ]

    right_meta = html.escape(
        f"Streak {stats['current_streak']}d (best {stats['best_streak']}d)  ·  "
        f"{stats['last_year_contributions']} in 12m  ·  {stats['issues_total']} issues"
    )
    body = (
        '<text x="20" y="25" class="title">Activity</text>'
        f'<text x="816" y="25" text-anchor="end" class="muted">{right_meta}</text>'
        f'{"".join(month_labels)}'
        f'{"".join(cells)}'
        '<text x="30" y="175" class="subtle">Last 52 weeks</text>'
        '<text x="695" y="175" text-anchor="end" class="subtle">Less</text>'
        f'{"".join(legend)}'
        '<text x="806" y="175" text-anchor="end" class="subtle">More</text>'
    )
    return _svg_wrapper(836, 190, "GitHub Contribution Activity", body)


def render_pr_summary_card(stats: dict[str, Any]) -> str:
    """Render the Pull Requests summary component (counts only)."""
    bar_x, bar_y, bar_w = 20, 48, 374
    denom = max(stats["pr_total"], 1)
    merged_w = (stats["pr_merged"] / denom) * bar_w
    open_w = (stats["pr_open"] / denom) * bar_w
    closed_w = (stats["pr_closed"] / denom) * bar_w

    segments: list[str] = []
    cursor = float(bar_x)
    for seg_w, color in (
        (merged_w, THEME["merged"]),
        (open_w, THEME["open"]),
        (closed_w, THEME["closed"]),
    ):
        if seg_w > 0:
            segments.append(
                f'<rect x="{cursor:.2f}" y="{bar_y}" width="{seg_w:.2f}" height="7" fill="{color}"/>'
            )
            cursor += seg_w

    merge_rate = round((stats["pr_merged"] / denom) * 100) if stats["pr_total"] > 0 else 0
    defs = f'<clipPath id="pr-bar"><rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="7" rx="3.5"/></clipPath>'

    body = (
        '<text x="20" y="28" class="title">Pull Requests</text>'
        f'<text x="394" y="28" text-anchor="end" class="muted"><tspan fill="{THEME["text"]}" font-weight="600">{stats["pr_total"]}</tspan> total</text>'
        f'<rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="7" rx="3.5" fill="{THEME["track"]}"/>'
        f'<g clip-path="url(#pr-bar)">{"".join(segments)}</g>'
        f'<circle cx="24" cy="76" r="3.5" fill="{THEME["merged"]}"/>'
        f'<text x="32" y="80" class="muted">{stats["pr_merged"]} merged</text>'
        f'<circle cx="108" cy="76" r="3.5" fill="{THEME["open"]}"/>'
        f'<text x="116" y="80" class="muted">{stats["pr_open"]} open</text>'
        f'<text x="394" y="80" text-anchor="end" class="subtle">{stats["pr_repos_count"]} repos</text>'
        f'<text x="20" y="100" class="subtle">Merge rate {merge_rate}%</text>'
    )
    return _svg_wrapper(414, 116, "Pull Requests Summary", body, defs=defs)


def render_languages_card(stats: dict[str, Any]) -> str:
    """Render the Languages and repository summary component."""
    langs = [l for l in stats["languages"] if l["pct"] >= 0.5][:3]
    if not langs:
        langs = stats["languages"][:2] or [{"name": "Python", "pct": 100.0, "color": "#3572A5"}]

    bar_x, bar_y, bar_w = 20, 48, 374
    segments: list[str] = []
    cursor = float(bar_x)
    for lang in langs:
        seg_w = (lang["pct"] / 100.0) * bar_w
        if seg_w > 0:
            segments.append(
                f'<rect x="{cursor:.2f}" y="{bar_y}" width="{seg_w:.2f}" height="7" fill="{html.escape(lang["color"])}"/>'
            )
            cursor += seg_w

    legend: list[str] = []
    lx = 20
    for lang in langs:
        color = html.escape(lang["color"])
        label = f"{lang['name']} {lang['pct']:.1f}%"
        est_w = 18 + len(label) * 6.5 + 12
        if lx + est_w > 394:
            break
        legend.append(
            f'<circle cx="{lx + 4}" cy="76" r="3.5" fill="{color}"/>'
            f'<text x="{lx + 12}" y="80" class="muted">{html.escape(label)}</text>'
        )
        lx += int(est_w)

    own_names = ", ".join(r["name"] for r in stats["own_repos"][:2]) or "No own repos"
    defs = f'<clipPath id="lang-bar"><rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="7" rx="3.5"/></clipPath>'

    body = (
        '<text x="20" y="28" class="title">Languages</text>'
        f'<text x="394" y="28" text-anchor="end" class="muted">{stats["total_stars"]} star  ·  {stats["total_forks"]} forks</text>'
        f'<rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="7" rx="3.5" fill="{THEME["track"]}"/>'
        f'<g clip-path="url(#lang-bar)">{"".join(segments)}</g>'
        f'{"".join(legend)}'
        f'<text x="20" y="100" class="subtle">Own public repos: {html.escape(own_names)}</text>'
    )
    return _svg_wrapper(414, 116, "Top Languages", body, defs=defs)
