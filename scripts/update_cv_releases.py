"""Refresh the offline CV version index. Only fixed, public package names leave this script."""

import json
import re
from datetime import date
from pathlib import Path
from urllib.request import urlopen

OUTPUT = Path(__file__).resolve().parents[1] / "backend/jobpilot/cv_releases.json"
# Earliest major indexed. Preview builds, dist-tags and unpublished versions are excluded.
NPM = {
    "next": 9,
    "react": 16,
    "vue": 2,
    "@angular/core": 12,
    "typescript": 3,
    "react-router": 5,
    "vite": 2,
    "svelte": 3,
    "express": 4,
}
PYPI = {"django": 2, "fastapi": 0, "pydantic": 1, "sqlalchemy": 1}


def fetch(url: str) -> dict:
    with urlopen(url, timeout=45) as response:
        return json.load(response)


def build() -> dict:
    result = {}
    for package, start in (NPM | PYPI).items():
        if package in NPM:
            data = fetch("https://registry.npmjs.org/" + package.replace("/", "%2f"))
            dates = {v: data["time"][v] for v in data["versions"] if v in data["time"]}
        else:
            data = fetch(f"https://pypi.org/pypi/{package}/json")
            dates = {
                v: min(f["upload_time_iso_8601"] for f in files)
                for v, files in data["releases"].items()
                if files
            }
        rows: dict[str, dict[str, str]] = {}
        for version, stamp in dates.items():
            if not re.fullmatch(r"\d+\.\d+(?:\.\d+)?", version):
                continue
            major, minor, *patch = version.split(".")
            if int(major) >= start:
                rows.setdefault(f"{major}.{minor}", {})[patch[0] if patch else "0"] = stamp[:10]
        if not rows:
            raise ValueError(f"No stable releases found for {package}")
        result[package] = rows
    nodes: dict[str, dict[str, str]] = {}
    for item in fetch("https://nodejs.org/dist/index.json"):
        match = re.fullmatch(r"v(\d+\.\d+)\.(\d+)", item["version"])
        if match and int(match[1].split(".")[0]) >= 12:
            nodes.setdefault(match[1], {})[match[2]] = item["date"]
    result["node"] = nodes

    python: dict[str, dict[str, str]] = {}
    for pep in (494, 537, 569, 596, 619, 664, 693, 719, 745, 790):
        with urlopen(
            f"https://raw.githubusercontent.com/python/peps/main/peps/pep-{pep:04d}.rst", timeout=20
        ) as response:
            schedule = response.read().decode()
        for minor, patch, stamp in re.findall(
            r"^- (3\.\d+)\.(\d+)(?: final)?: [^\n\d]*(\d{4}-\d\d-\d\d)", schedule, re.MULTILINE
        ):
            if date.fromisoformat(stamp) <= date.today():
                python.setdefault(minor, {})[patch] = stamp
    if len(python) < 9 or not nodes:
        raise ValueError("Incomplete release history")
    result["python"] = python
    return result


if __name__ == "__main__":
    # One line per minor series keeps refreshes reviewable.
    lines = []
    for name, series in build().items():
        formatted = ",\n".join(
            f'    "{minor}": ' + json.dumps(patches, sort_keys=True)
            for minor, patches in sorted(series.items())
        )
        lines.append(f'  "{name}": {{\n' + formatted + "\n  }")
    OUTPUT.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8")
