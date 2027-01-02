"""Check the version, title, and changelog of a change to main. CI only."""

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NUMBER = r"(?:0|[1-9]\d*)"
TITLE = re.compile(rf"Release v({NUMBER}\.{NUMBER}\.{NUMBER}): \S(?:.*\S)?")


def parts(version):
    return tuple(int(n) for n in version.split("."))


def next_versions(version):
    major, minor, patch = parts(version)
    return {(major, minor, patch + 1), (major, minor + 1, 0), (major + 1, 0, 0)}


def check_title(title, version):
    # GitHub adds the pull request number when it merges.
    match = TITLE.fullmatch(re.sub(r" \(#\d+\)$", "", title))
    if not match:
        return [f"Use the title 'Release v{version}: short overview'. Found: {title!r}"]
    if match[1] != version:
        return [f"The title says v{match[1]}, but manifest.json says {version}."]
    return []


def sections(text):
    """List each changelog heading with its text, without the links at the bottom."""
    body = re.sub(r"^\[[^\]]+\]: \S+$", "", text, flags=re.MULTILINE)
    found = []
    for part in re.split(r"^## ", body, flags=re.MULTILINE)[1:]:
        heading, _, rest = part.partition("\n")
        found.append((heading.strip(), rest.strip()))
    return found


def check_released(text, base_text, version=""):
    """Released sections are final. VERSION is the one a release pull request adds."""
    now, released = (
        [pair for pair in sections(source) if pair[0] != "[Unreleased]"] for source in (text, base_text)
    )
    if version and now and now[0][0].startswith(f"[{version}] - "):
        now = now[1:]
    if now == released:
        return []
    changed = sorted({heading for heading, _ in set(now) ^ set(released)}) or ["their order or number"]
    return [f"Released changelog sections must match main. Changed: {', '.join(changed)}"]


def check_changelog(text, version, previous):
    errors = []
    found = [*sections(text), ("", ""), ("", ""), ("", "")]
    headings = [heading for heading, _ in found]
    if found[0] != ("[Unreleased]", ""):
        errors.append("CHANGELOG.md needs an empty [Unreleased] section at the top.")
    try:
        name, _, day = headings[1].partition(" - ")
        valid = name == f"[{version}]" and date.fromisoformat(day).isoformat() == day
    except ValueError:
        valid = False
    if not valid:
        errors.append(
            f"The newest changelog section must be '[{version}] - YYYY-MM-DD'. Found: {headings[1]!r}"
        )
    elif not re.search(r"^- \S", found[1][1], re.MULTILINE):
        errors.append(f"The changelog section for {version} is empty.")
    if not headings[2].startswith(f"[{previous}] - "):
        errors.append(
            f"The changelog section after {version} must be {previous}. Found: {headings[2]!r}"
        )
    for name, span in (("Unreleased", f"v{version}...HEAD"), (version, f"v{previous}...v{version}")):
        if not re.search(rf"^\[{re.escape(name)}\]: \S+/compare/{re.escape(span)}$", text, re.MULTILINE):
            errors.append(f"The [{name}] link at the bottom of CHANGELOG.md must compare {span}.")
    return errors


def check_change(title, version, base_version, changelog, base_changelog):
    """Return problems with a pull request into main, or with the commit it became."""
    if not re.fullmatch(rf"{NUMBER}\.{NUMBER}\.{NUMBER}", version):
        return [f"The version in manifest.json must look like 1.2.3. Found: {version!r}"]
    added = version if version != base_version else ""
    errors = check_released(changelog, base_changelog, added)
    if not added and not re.match(r"Release v\d", title):
        return errors
    if not title.startswith("Release"):
        return [
            *errors,
            f"Only a release pull request changes the version. Put it back to {base_version}.",
        ]
    errors += check_title(title, version)
    if parts(version) not in next_versions(base_version):
        errors.append(
            f"{version} does not follow {base_version}. Raise one number and reset the ones after it."
        )
    return errors + check_changelog(changelog, version, base_version)


def manifest_version(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))["version"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--title", required=True)
    parser.add_argument("--base-manifest", required=True)
    parser.add_argument("--base-changelog", required=True)
    args = parser.parse_args(argv)
    errors = check_change(
        args.title,
        manifest_version(ROOT / "manifest.json"),
        manifest_version(args.base_manifest),
        (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"),
        Path(args.base_changelog).read_text(encoding="utf-8"),
    )
    for error in errors:
        print(error, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
