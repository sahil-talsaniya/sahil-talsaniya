#!/usr/bin/env python3
"""Generate PR summary and contribution badge SVGs and update README.md."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import urllib.parse
from pathlib import Path
from typing import Any

from components import render_org_badge_svg, render_pr_waffle_svg
from github_data import collect_pr_profile

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"
ORGS_DIR = ASSETS_DIR / "orgs"
README_PATH = ROOT / "README.md"
USERNAME = os.environ.get("GITHUB_USERNAME", "sahil-talsaniya")


def slugify(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", name).strip("-")


def short_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


def render_profile_block(
    data: dict[str, Any], hashes: dict[str, str]
) -> str:
    login = data["login"]
    search_all = (
        f"https://github.com/search?q=is%3Apr+author%3A{urllib.parse.quote(login)}"
        f"+-user%3A{urllib.parse.quote(login)}&type=pullrequests"
    )
    alt_summary = (
        f"{data['total']} pull requests: "
        f"{data['merged']} merged, {data['open']} open, {data['closed']} closed"
    )

    prs_dark_v = hashes["prs-dark.svg"]
    prs_light_v = hashes["prs-light.svg"]

    lines = [
        f'<a href="{search_all}"><picture>'
        f'<source media="(prefers-color-scheme: dark)" srcset="assets/prs-dark.svg?v={prs_dark_v}">'
        f'<img src="assets/prs-light.svg?v={prs_light_v}" alt="{alt_summary}"></picture></a>',
        "",
        "### Open source contributions",
        "",
    ]

    for repo in data["repos"]:
        slug = slugify(repo["name_with_owner"])
        q = urllib.parse.quote(
            f"is:pr author:{login} repo:{repo['name_with_owner']}", safe=":"
        )
        href = f"https://github.com/search?q={q}&type=pullrequests"
        parts = []
        if repo["merged"]:
            parts.append(f"{repo['merged']} merged")
        if repo["open"]:
            parts.append(f"{repo['open']} open")
        if repo["closed"]:
            parts.append(f"{repo['closed']} closed")
        alt = f"{repo['name']}: {', '.join(parts)}"
        dark_v = hashes[f"orgs/{slug}-dark.svg"]
        light_v = hashes[f"orgs/{slug}-light.svg"]
        lines.append(
            f'<a href="{href}"><picture>'
            f'<source media="(prefers-color-scheme: dark)" srcset="assets/orgs/{slug}-dark.svg?v={dark_v}">'
            f'<img src="assets/orgs/{slug}-light.svg?v={light_v}" width="165" alt="{alt}"></picture></a>'
        )

    return "\n".join(lines)


def update_readme(profile_block: str) -> None:
    content = README_PATH.read_text(encoding="utf-8")
    pattern = re.compile(
        r"<!-- profile:start -->.*?<!-- profile:end -->",
        re.DOTALL,
    )
    replacement = f"<!-- profile:start -->\n\n{profile_block}\n\n<!-- profile:end -->"
    if not pattern.search(content):
        raise RuntimeError("Could not find <!-- profile:start --> ... <!-- profile:end --> markers in README.md")
    README_PATH.write_text(pattern.sub(replacement, content, count=1), encoding="utf-8")


def main() -> None:
    data = collect_pr_profile(USERNAME)
    hashes: dict[str, str] = {}

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    if ORGS_DIR.exists():
        shutil.rmtree(ORGS_DIR)
    ORGS_DIR.mkdir(parents=True, exist_ok=True)

    for mode in ("light", "dark"):
        filename = f"prs-{mode}.svg"
        svg = render_pr_waffle_svg(data, mode)
        (ASSETS_DIR / filename).write_text(svg, encoding="utf-8")
        hashes[filename] = short_hash(svg)

    for idx, repo in enumerate(data["repos"]):
        slug = slugify(repo["name_with_owner"])
        for mode in ("light", "dark"):
            filename = f"{slug}-{mode}.svg"
            svg = render_org_badge_svg(repo, mode, idx)
            (ORGS_DIR / filename).write_text(svg, encoding="utf-8")
            hashes[f"orgs/{filename}"] = short_hash(svg)

    update_readme(render_profile_block(data, hashes))
    print(f"Generated PR waffle + {len(data['repos'])} contribution badges for {USERNAME}")


if __name__ == "__main__":
    main()
