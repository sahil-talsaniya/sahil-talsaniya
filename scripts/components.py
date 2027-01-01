"""SVG renderers matching the minimalist PR waffle + contribution grid UI."""

from __future__ import annotations

import html
import math
from typing import Any

FONT_STACK = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"

PALETTES = {
    "light": {
        "text": "#1f2328",
        "muted": "#656d76",
        "border": "#d0d7de",
        "avatar_bg": "#f6f8fa",
        "merged": "#8250df",
        "open": "#1a7f37",
        "closed": "#cf222e",
    },
    "dark": {
        "text": "#e6edf3",
        "muted": "#8b949e",
        "border": "#30363d",
        "avatar_bg": "#161b22",
        "merged": "#8957e5",
        "open": "#2ea043",
        "closed": "#f85149",
    },
}


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def render_pr_waffle_svg(data: dict[str, Any], mode: str) -> str:
    """Render the PR total + colored waffle grid + status legend SVG."""
    p = PALETTES[mode]
    total = data["total"]
    merged = data["merged"]
    opened = data["open"]
    closed = data["closed"]

    squares = (
        [p["merged"]] * merged
        + [p["open"]] * opened
        + [p["closed"]] * closed
    )

    if total <= 12:
        rows = 2 if total > 5 else 1
        cols = max(math.ceil(total / rows), 1)
    elif total <= 40:
        rows = 4
        cols = math.ceil(total / rows)
    else:
        rows = min(max(math.ceil(total / 18), 5), 10)
        cols = math.ceil(total / rows)

    cell = 13
    gap = 3
    pitch = cell + gap
    grid_x = 122
    grid_h = rows * pitch - gap
    height = max(grid_h + 24, 108)
    grid_y = (height - grid_h) / 2.0

    # Fill column-by-column so merged sits cleanly on the left and open/closed on the right
    rects: list[str] = []
    for idx, color in enumerate(squares):
        col = idx // rows
        row = idx % rows
        rx = grid_x + col * pitch
        ry = grid_y + row * pitch
        rects.append(
            f'<rect x="{rx:.1f}" y="{ry:.1f}" width="{cell}" height="{cell}" rx="3" fill="{color}"/>'
        )

    grid_w = cols * pitch - gap if total > 0 else 0
    legend_x = max(grid_x + grid_w + 34, 240)
    width = legend_x + 130

    num_y = height / 2.0 + 6
    sub_y = num_y + 22
    leg_top = (height - 62) / 2.0 + 10

    legend_rows = [
        (p["merged"], merged, "merged", leg_top),
        (p["open"], opened, "open", leg_top + 24),
        (p["closed"], closed, "closed", leg_top + 48),
    ]
    legend_svg = []
    for color, count, label, ly in legend_rows:
        legend_svg.append(
            f'<rect x="{legend_x}" y="{ly - 9:.1f}" width="11" height="11" rx="2.5" fill="{color}"/>'
            f'<text x="{legend_x + 20}" y="{ly:.1f}" class="leg">'
            f'<tspan class="leg-num">{count}</tspan> {label}</text>'
        )

    return f"""<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{total} pull requests: {merged} merged, {opened} open, {closed} closed">
  <style>
    .big {{ font: 700 48px {FONT_STACK}; fill: {p['text']}; letter-spacing: -1.5px; }}
    .sub {{ font: 400 13.5px {FONT_STACK}; fill: {p['muted']}; }}
    .leg {{ font: 400 13px {FONT_STACK}; fill: {p['muted']}; }}
    .leg-num {{ font: 600 13px {FONT_STACK}; fill: {p['text']}; }}
  </style>
  <text x="0" y="{num_y:.1f}" class="big">{total}</text>
  <text x="2" y="{sub_y:.1f}" class="sub">pull requests</text>
  {"".join(rects)}
  {"".join(legend_svg)}
</svg>
"""


def render_org_badge_svg(repo: dict[str, Any], mode: str, idx: int) -> str:
    """Render a compact repo/org badge with avatar, name, and PR status squares."""
    p = PALETTES[mode]
    width = 178
    height = 44
    clip_id = f"av-{mode}-{idx}"

    avatar_uri = repo.get("avatar_data_uri") or ""
    if avatar_uri:
        avatar_el = (
            f'<image href="{avatar_uri}" x="1" y="7" width="28" height="28" '
            f'clip-path="url(#{clip_id})" preserveAspectRatio="xMidYMid slice"/>'
        )
    else:
        initial = html.escape((repo["name"][:1] or "?").upper())
        avatar_el = (
            f'<rect x="1" y="7" width="28" height="28" rx="6" fill="{p["avatar_bg"]}"/>'
            f'<text x="15" y="25" text-anchor="middle" class="title">{initial}</text>'
        )

    squares = (
        [p["merged"]] * repo["merged"]
        + [p["open"]] * repo["open"]
        + [p["closed"]] * repo["closed"]
    )
    max_squares = 11
    shown = squares[:max_squares]
    extra = len(squares) - len(shown)

    sq_svg = []
    for s_idx, color in enumerate(shown):
        sx = 37 + s_idx * 10
        sq_svg.append(
            f'<rect x="{sx}" y="25" width="7.5" height="7.5" rx="2" fill="{color}"/>'
        )
    if extra > 0:
        ex = 37 + len(shown) * 10 + 2
        sq_svg.append(f'<text x="{ex}" y="32" class="extra">+{extra}</text>')

    display_name = html.escape(_truncate(repo["name"], 20))

    return f"""<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{display_name}">
  <style>
    .title {{ font: 500 12px {FONT_STACK}; fill: {p['text']}; }}
    .extra {{ font: 500 9.5px {FONT_STACK}; fill: {p['muted']}; }}
  </style>
  <defs>
    <clipPath id="{clip_id}">
      <rect x="1" y="7" width="28" height="28" rx="6"/>
    </clipPath>
  </defs>
  {avatar_el}
  <rect x="1" y="7" width="28" height="28" rx="6" stroke="{p['border']}" stroke-width="0.8"/>
  <text x="37" y="18" class="title">{display_name}</text>
  {"".join(sq_svg)}
</svg>
"""
