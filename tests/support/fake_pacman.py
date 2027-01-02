"""Fast POSIX /bin/sh fake pacman, pacman-conf, and omarchy stubs with cached sync DB."""

from __future__ import annotations

import io
import os
import shlex
import tarfile

_SAMPLE_DB_BYTES: bytes | None = None


def sample_sync_db_bytes(name: str = "sample-1.0-1") -> bytes:
    """Return bytes of a valid gzipped Arch sync database tar archive (cached for default name)."""
    global _SAMPLE_DB_BYTES
    if name == "sample-1.0-1" and _SAMPLE_DB_BYTES is not None:
        return _SAMPLE_DB_BYTES
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        data = b"%NAME%\nsample\n"
        info = tarfile.TarInfo(f"{name}/desc")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    payload = buf.getvalue()
    if name == "sample-1.0-1":
        _SAMPLE_DB_BYTES = payload
    return payload


def _printf_lines(values: list[str], fmt: str = "%s\\n") -> str:
    if not values:
        return "printf '\\n'"
    quoted = " ".join(shlex.quote(v) for v in values)
    return f"printf '{fmt}' {quoted}"


def _build_pacman_script(installed: dict[str, str], repository: dict[str, str | list[str]]) -> str:
    packages = sorted(set(installed.values()))

    qq_cases = "\n".join(
        f"      {shlex.quote(k)}) printf '%s\\n' {shlex.quote(v)}; exit 0 ;;"
        for k, v in installed.items()
    )
    installed_pattern = "|".join(shlex.quote(k) for k in installed)

    slq_pkgs = [k for k, v in repository.items() if k == v]
    si_cases = "\n".join(
        f"      {shlex.quote(k)}) printf 'Name : %s\\n' {shlex.quote(k)}; exit 0 ;;" for k in slq_pkgs
    )
    sddp_cases = "\n".join(
        f"      {shlex.quote(k)}) printf '%s\\n' {shlex.quote(v if isinstance(v, str) else v[0])}; exit 0 ;;"
        for k, v in repository.items()
    )
    ssq_cases_list = []
    for k, v in repository.items():
        vals = [v] if isinstance(v, str) else list(v)
        ssq_cases_list.append(f"      {shlex.quote(k)}) {_printf_lines(vals)}; exit 0 ;;")
    ssq_cases = "\n".join(ssq_cases_list)

    if installed_pattern:
        t_loop = (
            "    missing=0\n"
            '    for _x in "$@"; do\n'
            '      case "$_x" in\n'
            f"        {installed_pattern}) ;;\n"
            "        *) printf '%s\\n' \"$_x\"; missing=1 ;;\n"
            "      esac\n"
            "    done\n"
            "    [ \"$missing\" -eq 0 ] && printf '\\n'\n"
        )
    else:
        t_loop = (
            '    if [ "$#" -gt 0 ]; then\n'
            "      printf '%s\\n' \"$@\"\n"
            "    else\n"
            "      printf '\\n'\n"
            "    fi\n"
        )

    return f"""#!/bin/sh
flag="$1"
key=""
for _a in "$@"; do
  key="$_a"
done
case "$flag" in
  -Qq)
    case "$key" in
{qq_cases}
      *) exit 1 ;;
    esac
    ;;
  -Q)
    {_printf_lines(packages, "%s 1.0\\n")}
    exit 0
    ;;
  -Qqe|-Qqn)
    {_printf_lines(packages)}
    exit 0
    ;;
  -T)
    shift
{t_loop}    exit 127
    ;;
  -Slq)
    {_printf_lines(slq_pkgs)}
    exit 0
    ;;
  -Si)
    case "$key" in
{si_cases}
      *) printf "error: package '%s' was not found\\n" "$key" >&2; exit 1 ;;
    esac
    ;;
  -Sddp)
    case "$key" in
{sddp_cases}
      *) printf 'error: target not found: %s\\n' "$key" >&2; exit 1 ;;
    esac
    ;;
  -Ssq)
    s="$key"
    while :; do
      case "$s" in
        '^'*) s="${{s#^}}" ;;
        '$'*) s="${{s#\\$}}" ;;
        *) break ;;
      esac
    done
    while :; do
      case "$s" in
        *'^') s="${{s%^}}" ;;
        *'$') s="${{s%\\$}}" ;;
        *) break ;;
      esac
    done
    clean=""
    rest="$s"
    while :; do
      case "$rest" in
        *\\\\*)
          clean="${{clean}}${{rest%%\\\\*}}"
          rest="${{rest#*\\\\}}"
          ;;
        *)
          clean="${{clean}}${{rest}}"
          break
          ;;
      esac
    done
    case "$clean" in
{ssq_cases}
      *) printf '\\n'; exit 0 ;;
    esac
    ;;
  *)
    exit 1
    ;;
esac
"""


def fake_pacman(case, installed=None, repository=None, defaults=()):
    """Put a fast /bin/sh pacman, pacman-conf, and omarchy on PATH with a healthy cached sync DB."""
    tools = case.base / "fake-pacman"
    tools.mkdir(exist_ok=True)
    pacman = tools / "pacman"
    pacman.write_text(_build_pacman_script(installed or {}, repository or {}))
    pacman.chmod(0o755)

    database = tools / "sample.db"
    if not database.exists():
        database.write_bytes(sample_sync_db_bytes())

    conf = tools / "pacman-conf"
    conf.write_text(f"#!/bin/sh\necho {shlex.quote(str(database.with_suffix('')))}\n")
    conf.chmod(0o755)

    omarchy = tools / "omarchy"
    defaults_line = (
        f"printf '%s\\n' {' '.join(shlex.quote(d) for d in defaults)}" if defaults else "printf '\\n'"
    )
    omarchy.write_text(
        '#!/bin/sh\ncase "$1" in\n'
        "region) echo us ;;\n"
        "commands) echo '{\"commands\": []}' ;;\n"
        f"pkg) {defaults_line} ;;\n"
        "esac\n"
    )
    omarchy.chmod(0o755)

    stock = case.base / "fake-omarchy"
    (stock / "install").mkdir(parents=True, exist_ok=True)
    (stock / "install/omarchy-base.packages").write_text("")
    case.env["OMARCHY_PATH"] = str(stock)
    prefix = str(tools) + os.pathsep
    if not case.env["PATH"].startswith(prefix):
        case.env["PATH"] = prefix + case.env["PATH"]
