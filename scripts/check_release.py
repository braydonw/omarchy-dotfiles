"""Check versions and titles for pull requests and commits on main. CI only."""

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
    match = TITLE.fullmatch(title)
    if not match or re.search(r"\(#\d+\)$", title):
        return [
            f"Use 'Release v{version}: short overview', without a pull request number. Found: {title!r}"
        ]
    if match[1] != version:
        return [f"The title says v{match[1]}, but manifest.json says {version}."]
    return []


def sections(text):
    """Map each changelog heading to its text, without the links at the bottom."""
    body = re.split(r"^\[Unreleased\]: ", text, maxsplit=1, flags=re.MULTILINE)[0]
    found = {}
    for part in re.split(r"^## ", body, flags=re.MULTILINE)[1:]:
        heading, _, rest = part.partition("\n")
        found[heading.strip()] = rest.strip()
    return found


def check_released(text, main_text):
    """Released sections are final. Merges can move a new entry into one without a conflict."""
    released = sections(main_text)
    return [
        f"The changelog section {heading} is already released and must match main. Move new entries to [Unreleased]."
        for heading, body in sections(text).items()
        if heading != "[Unreleased]" and body != released.get(heading, body)
    ]


def check_changelog(text, version, previous):
    errors = []
    found = sections(text)
    headings = [*found, "", "", ""]
    if headings[0] != "[Unreleased]" or found["[Unreleased]"]:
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
    elif not re.search(r"^- \S", found[headings[1]], re.MULTILINE):
        errors.append(f"The changelog section for {version} is empty.")
    if not headings[2].startswith(f"[{previous}] - "):
        errors.append(
            f"The changelog section after {version} must be {previous}. Found: {headings[2]!r}"
        )
    for name, span in (("Unreleased", f"v{version}...HEAD"), (version, f"v{previous}...v{version}")):
        if not re.search(rf"^\[{re.escape(name)}\]: \S+/compare/{re.escape(span)}$", text, re.MULTILINE):
            errors.append(f"The [{name}] link at the bottom of CHANGELOG.md must compare {span}.")
    return errors


def check_pr(base, title, version, base_version, main_version, changelog, main_changelog):
    """Return problems with a pull request into main or dev."""
    errors = check_released(changelog, main_changelog)
    if base == "main":
        errors += check_title(title, version)
        if parts(version) not in next_versions(base_version):
            errors.append(
                f"{version} does not follow {base_version}. Raise one number and reset the ones after it."
            )
        return errors + check_changelog(changelog, version, base_version)
    # After a release, a sync pull request brings main's version into dev.
    if version not in (base_version, main_version):
        errors.append(f"Only a release pull request changes the version. Put it back to {base_version}.")
    return errors


def manifest_version(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))["version"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commit = commands.add_parser("commit")
    commit.add_argument("--title", required=True)
    pr = commands.add_parser("pr")
    pr.add_argument("--title", required=True)
    pr.add_argument("--base", required=True)
    pr.add_argument("--base-manifest", required=True)
    pr.add_argument("--main-manifest", required=True)
    pr.add_argument("--main-changelog", required=True)
    dev = commands.add_parser("dev")
    dev.add_argument("--main-changelog", required=True)
    args = parser.parse_args(argv)

    version = manifest_version(ROOT / "manifest.json")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    if args.command == "commit":
        errors = check_title(args.title, version)
    elif args.command == "dev":
        errors = check_released(changelog, Path(args.main_changelog).read_text(encoding="utf-8"))
    else:
        errors = check_pr(
            args.base,
            args.title,
            version,
            manifest_version(args.base_manifest),
            manifest_version(args.main_manifest),
            changelog,
            Path(args.main_changelog).read_text(encoding="utf-8"),
        )
    for error in errors:
        print(error, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
