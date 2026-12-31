#!/usr/bin/env python3
"""Generate modular GitHub profile SVG components and update README.md."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from components import (
    render_activity_card,
    render_languages_card,
    render_overview_card,
    render_pr_summary_card,
)
from github_data import collect_stats, get_token

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"
README_PATH = ROOT / "README.md"
USERNAME = os.environ.get("GITHUB_USERNAME", "sahil-talsaniya")


def render_repo_links(stats: dict[str, Any]) -> str:
    links = [f"[{r['name']}]({r['url']})" for r in stats["own_repos"][:5]]
    if not links:
        return ""
    return "**Repositories:** " + " · ".join(links)


def update_readme(repo_links: str) -> None:
    content = README_PATH.read_text(encoding="utf-8")
    pattern = re.compile(
        r"<!-- STATS:START -->.*?<!-- STATS:END -->",
        re.DOTALL,
    )
    replacement = f"<!-- STATS:START -->\n{repo_links}\n<!-- STATS:END -->"
    if not pattern.search(content):
        raise RuntimeError("Could not find <!-- STATS:START --> ... <!-- STATS:END --> markers in README.md")
    README_PATH.write_text(pattern.sub(replacement, content, count=1), encoding="utf-8")


def main() -> None:
    token = get_token()
    stats = collect_stats(USERNAME, token)

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    components = {
        "overview.svg": render_overview_card(stats),
        "activity.svg": render_activity_card(stats),
        "pull-requests.svg": render_pr_summary_card(stats),
        "languages.svg": render_languages_card(stats),
    }
    for filename, svg in components.items():
        (ASSETS_DIR / filename).write_text(svg, encoding="utf-8")

    update_readme(render_repo_links(stats))
    print(f"Generated {len(components)} profile components for {USERNAME}")


if __name__ == "__main__":
    main()
