"""Start a new version: python scripts/bump_version.py minor|patch|X.Y.Z"""

import json
import re
import sys
from datetime import date
from pathlib import Path

import check_release

ROOT = Path(__file__).resolve().parents[1]


def bump(manifest, changelog, wanted, day):
    """Return the version, manifest, and changelog, with everything in [Unreleased] under the version."""
    old = json.loads(manifest)["version"]
    major, minor, patch = check_release.parts(old)
    version = {"minor": f"{major}.{minor + 1}.0", "patch": f"{major}.{minor}.{patch + 1}"}.get(
        wanted, wanted
    )
    new_manifest = manifest.replace(f'"version": "{old}"', f'"version": "{version}"', 1)
    text = changelog.replace("## [Unreleased]\n", f"## [Unreleased]\n\n## [{version}] - {day}\n", 1)
    link = re.search(r"^\[Unreleased\]: (\S+/compare/)\S+$", text, re.MULTILINE)
    if link:
        links = f"[Unreleased]: {link[1]}v{version}...HEAD\n[{version}]: {link[1]}v{old}...v{version}"
        text = text.replace(link[0], links, 1)
    errors = check_release.check_change(f"Release v{version}: x", version, old, text, changelog)
    if json.loads(new_manifest)["version"] != version:
        errors.append("manifest.json was not updated.")
    if errors:
        raise ValueError("\n".join(errors))
    return version, new_manifest, text


def main(args):
    if len(args) != 1 or args[0].startswith("-"):
        print(__doc__, file=sys.stderr)
        return 2
    files = ROOT / "manifest.json", ROOT / "CHANGELOG.md"
    try:
        version, *texts = bump(
            *(f.read_text(encoding="utf-8") for f in files), args[0], date.today().isoformat()
        )
    except ValueError as error:
        print(f"Nothing changed. {error}", file=sys.stderr)
        return 1
    for file, text in zip(files, texts, strict=True):
        file.write_text(text, encoding="utf-8")
    print(f"Now {version}. Title the pull request 'Release v{version}: short overview'.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
