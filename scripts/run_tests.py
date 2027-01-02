#!/usr/bin/env python3
"""Parallel, isolated, shardable stdlib test runner for Omasync."""

from __future__ import annotations

import argparse
import concurrent.futures
import fnmatch
import json
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = ROOT / "tests"
GUI_EXTRA_FILES = frozenset({"test_panel_protocol.py"})
DEFAULT_CHUNK_SIZE = 8
MIN_CHUNK_BYTES = 16_000
DEFAULT_UNIT_TIMEOUT = 300

_RAN_RE = re.compile(r"^Ran (\d+) tests? in ", re.MULTILINE)
_STATUS_RE = re.compile(r"^(OK|FAILED)(?: \(([^)]+)\))?$", re.MULTILINE)
_SKIP_LINE_RE = re.compile(r"^(test_\S+ \([^)]+\)) \.\.\. skipped (['\"].*['\"])$", re.MULTILINE)

_DISCOVER_IDS_CODE = """
import json, sys, unittest
tests_dir = sys.argv[1]
names = sys.argv[2:]
loader = unittest.TestLoader()
out = {}
def collect(suite, ids):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            collect(item, ids)
        else:
            ids.append(item.id())
for name in names:
    try:
        suite = loader.discover(tests_dir, pattern=name)
        ids = []
        collect(suite, ids)
        if not any(i.startswith("unittest.loader._FailedTest") for i in ids):
            out[name] = ids
    except Exception:
        pass
print(json.dumps(out))
"""


@dataclass
class FileResult:
    name: str
    returncode: int
    duration: float
    tests: int
    failures: int
    errors: int
    skipped: int
    output: str
    skip_notes: list[str] = field(default_factory=list)


@dataclass
class WorkUnit:
    path: Path
    label: str
    weight: int
    test_ids: list[str] | None = None


def _is_gui_file(path: Path) -> bool:
    return path.name.startswith("test_gui_") or path.name in GUI_EXTRA_FILES


def discover_files(
    *,
    pattern: str = "test_*.py",
    unit_only: bool = False,
    gui_only: bool = False,
    targets: list[str] | None = None,
) -> list[Path]:
    files = sorted(p for p in TESTS_DIR.iterdir() if p.is_file() and fnmatch.fnmatch(p.name, pattern))
    if unit_only:
        files = [p for p in files if not p.name.startswith("test_gui_")]
    elif gui_only:
        files = [p for p in files if _is_gui_file(p)]

    if targets:
        wanted: list[Path] = []
        seen: set[Path] = set()
        for raw in targets:
            norm = raw.strip()
            candidates = [
                p
                for p in files
                if p.name == norm
                or p.stem == norm
                or str(p.relative_to(ROOT)) == norm
                or str(p) == norm
                or fnmatch.fnmatch(p.name, norm)
            ]
            if not candidates:
                raise SystemExit(f"No test files matched target: {raw}")
            for p in candidates:
                if p not in seen:
                    seen.add(p)
                    wanted.append(p)
        files = wanted
    return files


def parse_shard(spec: str) -> tuple[int, int]:
    parts = spec.split("/")
    if len(parts) != 2:
        raise SystemExit(f"Invalid --shard value {spec!r}; expected K/N (1-indexed).")
    try:
        index, total = int(parts[0]), int(parts[1])
    except ValueError as err:
        raise SystemExit(f"Invalid --shard value {spec!r}; expected integers K/N.") from err
    if total < 1 or not (1 <= index <= total):
        raise SystemExit(f"Invalid --shard value {spec!r}; expected 1 <= K <= N.")
    return index, total


def shard_files(files: list[Path], index: int, total: int) -> list[Path]:
    """Deterministic longest-first bin packing by file size so CI shards finish evenly."""
    weighted = sorted(files, key=lambda p: (-p.stat().st_size, p.name))
    bins: list[list[Path]] = [[] for _ in range(total)]
    loads = [0] * total
    for path in weighted:
        lightest = min(range(total), key=lambda i: (loads[i], i))
        bins[lightest].append(path)
        loads[lightest] += max(path.stat().st_size, 1)
    return bins[index - 1]


def _parse_unittest_summary(output: str, returncode: int) -> tuple[int, int, int, int]:
    ran_match = _RAN_RE.search(output)
    tests = int(ran_match.group(1)) if ran_match else 0
    failures = errors = skipped = 0
    status_matches = list(_STATUS_RE.finditer(output))
    if status_matches:
        details = status_matches[-1].group(2) or ""
        for part in details.split(","):
            part = part.strip()
            if "=" in part:
                k, v = part.split("=", 1)
                count = int(v.strip())
                if k.strip() == "failures":
                    failures = count
                elif k.strip() == "errors":
                    errors = count
                elif k.strip() == "skipped":
                    skipped = count
    if (returncode != 0 or tests == 0) and failures == 0 and errors == 0:
        errors = 1
    return tests, failures, errors, skipped


def _parse_skip_notes(output: str) -> list[str]:
    return [f"{m.group(1)}: {m.group(2)}" for m in _SKIP_LINE_RE.finditer(output)]


def _subprocess_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env.setdefault("QT_QUICK_BACKEND", "software")
    return env


def _discover_test_ids(files: list[Path]) -> dict[str, list[str]]:
    if not files:
        return {}
    env = _subprocess_env()
    proc = subprocess.run(
        [sys.executable, "-B", "-c", _DISCOVER_IDS_CODE, str(TESTS_DIR), *(p.name for p in files)],
        cwd=ROOT,
        env=env,
        stdin=subprocess.DEVNULL,
        text=True,
        errors="replace",
        capture_output=True,
        timeout=60,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return {}
    try:
        data = json.loads(proc.stdout.strip().splitlines()[-1])
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def build_work_units(files: list[Path], *, jobs: int, chunk_size: int) -> list[WorkUnit]:
    """Split large non-GUI test files into method chunks when running in parallel."""
    ordered = sorted(files, key=lambda p: (-p.stat().st_size, p.name))
    if jobs <= 1 or chunk_size <= 0:
        return [WorkUnit(path=p, label=p.name, weight=p.stat().st_size) for p in ordered]

    candidates = [
        p for p in ordered if not p.name.startswith("test_gui_") and p.stat().st_size >= MIN_CHUNK_BYTES
    ]
    discovered = _discover_test_ids(candidates)
    units: list[WorkUnit] = []
    for path in ordered:
        size = path.stat().st_size
        ids = discovered.get(path.name)
        if ids and len(ids) > chunk_size:
            chunks = [ids[i : i + chunk_size] for i in range(0, len(ids), chunk_size)]
            per_chunk_weight = max(size // len(chunks), 1)
            for idx, chunk in enumerate(chunks, 1):
                units.append(
                    WorkUnit(
                        path=path,
                        label=f"{path.name} [{idx}/{len(chunks)}]",
                        weight=per_chunk_weight,
                        test_ids=chunk,
                    )
                )
        else:
            units.append(WorkUnit(path=path, label=path.name, weight=size))
    return sorted(units, key=lambda u: (-u.weight, u.label))


def run_one_file(
    path: Path,
    *,
    verbose: bool = False,
    test_ids: list[str] | None = None,
    label: str | None = None,
    timeout: int = DEFAULT_UNIT_TIMEOUT,
) -> FileResult:
    env = _subprocess_env()
    if test_ids:
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{TESTS_DIR}{os.pathsep}{existing_pp}" if existing_pp else str(TESTS_DIR)
        cmd = [sys.executable, "-B", "-m", "unittest", "-v", *test_ids]
    else:
        cmd = [
            sys.executable,
            "-B",
            "-m",
            "unittest",
            "discover",
            "-s",
            str(TESTS_DIR),
            "-p",
            path.name,
            "-v",
        ]
    started = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            cwd=ROOT,
            env=env,
            stdin=subprocess.DEVNULL,
            text=True,
            errors="replace",
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        elapsed = time.monotonic() - started
        out_part = (
            exc.stdout.decode("utf-8", errors="replace")
            if isinstance(exc.stdout, bytes)
            else (exc.stdout or "")
        )
        err_part = (
            exc.stderr.decode("utf-8", errors="replace")
            if isinstance(exc.stderr, bytes)
            else (exc.stderr or "")
        )
        msg = f"Timed out after {timeout}s\n{out_part}{err_part}".rstrip()
        return FileResult(
            name=label or path.name,
            returncode=1,
            duration=elapsed,
            tests=0,
            failures=0,
            errors=1,
            skipped=0,
            output=msg,
        )
    elapsed = time.monotonic() - started
    output = proc.stdout + proc.stderr
    tests, failures, errors, skipped = _parse_unittest_summary(output, proc.returncode)
    returncode = proc.returncode if tests > 0 else (proc.returncode or 1)
    if tests == 0 and proc.returncode == 0:
        output = f"No tests ran in {label or path.name}.\n{output}".rstrip()
    return FileResult(
        name=label or path.name,
        returncode=returncode,
        duration=elapsed,
        tests=tests,
        failures=failures,
        errors=errors,
        skipped=skipped,
        output=output,
        skip_notes=_parse_skip_notes(output) if skipped else [],
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run Omasync test files in parallel subprocesses.")
    parser.add_argument(
        "--pattern", default="test_*.py", help="Filename glob inside tests/ (default: test_*.py)"
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--unit-only", action="store_true", help="Exclude test_gui_*.py files")
    group.add_argument(
        "--gui-only",
        action="store_true",
        help="Run only test_gui_*.py files and test_panel_protocol.py",
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=int,
        default=os.cpu_count() or 4,
        help="Maximum parallel worker subprocesses (default: CPU count)",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=DEFAULT_CHUNK_SIZE,
        help="Split large non-GUI test files into chunks of N tests when jobs > 1 (0 disables)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_UNIT_TIMEOUT,
        help=f"Per-unit timeout in seconds (default: {DEFAULT_UNIT_TIMEOUT})",
    )
    parser.add_argument("--shard", help="Run shard K/N (1-indexed balanced bin packing)")
    parser.add_argument(
        "--timing", action="store_true", help="Print per-file timings sorted slowest-first"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Print progress for each test file")
    parser.add_argument(
        "-f", "--failfast", action="store_true", help="Stop scheduling new files on failure"
    )
    parser.add_argument("targets", nargs="*", help="Optional test filenames, stems, or globs")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.jobs < 1:
        raise SystemExit("--jobs must be at least 1")
    if args.chunk_size < 0:
        raise SystemExit("--chunk-size must be non-negative")
    if args.timeout < 1:
        raise SystemExit("--timeout must be at least 1")

    files = discover_files(
        pattern=args.pattern,
        unit_only=args.unit_only,
        gui_only=args.gui_only,
        targets=args.targets or None,
    )
    if not files:
        print("No test files matched selection.", file=sys.stderr)
        return 1
    if args.shard:
        idx, total = parse_shard(args.shard)
        files = shard_files(files, idx, total)
        if not files:
            print("No test files selected.")
            return 0

    units = build_work_units(files, jobs=args.jobs, chunk_size=args.chunk_size)
    jobs = min(args.jobs, len(units))
    stop_event = threading.Event()
    results: list[tuple[str, FileResult]] = []
    started = time.monotonic()

    def worker(unit: WorkUnit) -> tuple[str, FileResult] | None:
        if args.failfast and stop_event.is_set():
            return None
        res = run_one_file(
            unit.path,
            verbose=args.verbose,
            test_ids=unit.test_ids,
            label=unit.label,
            timeout=args.timeout,
        )
        if res.returncode != 0 and args.failfast:
            stop_event.set()
        return unit.path.name, res

    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        future_map = {pool.submit(worker, u): u for u in units}
        for future in concurrent.futures.as_completed(future_map):
            item = future.result()
            if item is None:
                continue
            results.append(item)
            _, res = item
            if args.verbose or res.returncode != 0:
                status = "OK" if res.returncode == 0 else "FAIL"
                print(
                    f"[{status}] {res.name}: {res.tests} tests, {res.skipped} skipped ({res.duration:.2f}s)",
                    flush=True,
                )

    wall = time.monotonic() - started
    failed = [res for _, res in results if res.returncode != 0]
    total_tests = sum(res.tests for _, res in results)
    total_failures = sum(res.failures for _, res in results)
    total_errors = sum(res.errors for _, res in results)
    total_skipped = sum(res.skipped for _, res in results)
    ran_files = {fname for fname, _ in results}

    if failed:
        print("\n=== FAILURES ===", file=sys.stderr)
        for res in sorted(failed, key=lambda r: r.name):
            print(f"\n--- {res.name} (exit {res.returncode}, {res.duration:.2f}s) ---", file=sys.stderr)
            print(res.output.rstrip(), file=sys.stderr)

    if total_skipped:
        print("\n=== SKIPPED ===")
        for fname, res in sorted(results, key=lambda item: item[1].name):
            if res.skipped:
                if res.skip_notes:
                    for note in res.skip_notes:
                        print(f"  {fname}: {note}")
                else:
                    print(f"  {fname}: {res.skipped} skipped")

    if args.timing:
        by_file: dict[str, tuple[float, int]] = {}
        for fname, res in results:
            prev_dur, prev_tests = by_file.get(fname, (0.0, 0))
            by_file[fname] = (prev_dur + res.duration, prev_tests + res.tests)
        print("\n=== TIMING (slowest first, summed across chunks) ===")
        for fname, (dur, count) in sorted(by_file.items(), key=lambda kv: (-kv[1][0], kv[0])):
            print(f"  {dur:6.2f}s  {count:3d} tests  {fname}")

    summary = (
        f"\nRan {total_tests} tests across {len(ran_files)} files in {wall:.2f}s "
        f"(jobs={jobs}, failures={total_failures}, errors={total_errors}, skipped={total_skipped})"
    )
    print(summary)
    return 1 if failed or total_failures or total_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
