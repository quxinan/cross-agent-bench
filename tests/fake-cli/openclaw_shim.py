"""Stand-in for the OpenClaw CLI when running the A1 smoke test on Windows.

Tests point ``OPENCLAW_BIN`` at this file. On POSIX the bash double
(``openclaw-a1``) runs directly. On Windows there is no shebang handling and the
``bash`` first on PATH is often WSL's, which cannot see ``D:/...``.

Rather than translating paths across the git-bash boundary (git bash maps the
home directory into ``/c/Users/...``, and that mapping is unreliable when the
user name is non-ASCII), this shim gives the double relative arguments and runs
it with ``cwd`` set to the home directory, then rewrites only the temp prefix
that leaks into the payload.
"""

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DOUBLE = HERE / "openclaw-a1"

BASH_CANDIDATES = (
    r"C:\Users\瞿心妍\.workbuddy\binaries\PortableGit\versions\1.2.0\usr\bin\bash.exe",
    r"C:\Program Files\Git\bin\bash.exe",
    r"C:\Program Files\Git\usr\bin\bash.exe",
)


def _dynamic_candidates() -> list[str]:
    """Find Git Bash next to whichever git is on PATH, then under WorkBuddy.

    The hard-coded list goes stale as soon as PortableGit is upgraded
    (1.2.0 -> 1.3.0), so derive candidates from the live git install first.
    """
    found: list[str] = []
    import shutil

    git = shutil.which("git")
    if git:
        for parent in Path(git).resolve().parents:
            for relative in ("usr/bin/bash.exe", "bin/bash.exe"):
                candidate = parent / relative
                if candidate.is_file():
                    found.append(str(candidate))
    binaries = Path.home() / ".workbuddy" / "binaries" / "PortableGit" / "versions"
    if binaries.is_dir():
        for version in sorted(binaries.iterdir(), reverse=True):
            candidate = version / "usr" / "bin" / "bash.exe"
            if candidate.is_file():
                found.append(str(candidate))
    return found


def find_bash() -> str | None:
    """Return a bash that runs as Git Bash (probe: it can resolve /c)."""
    candidates = [os.environ.get("BENCH_BASH"), *_dynamic_candidates(), *BASH_CANDIDATES]
    for candidate in candidates:
        if not candidate or not Path(candidate).is_file():
            continue
        probe = subprocess.run(
            [candidate, "-c", "cygpath -u /c"],
            capture_output=True, encoding="utf-8", errors="replace",
        )
        if (probe.stdout or "").strip().endswith("/c"):
            return candidate
    return None


def to_posix(bash: str, path: Path) -> str:
    result = subprocess.run(
        [bash, "-c", f'cygpath -u "{path}"'],
        capture_output=True, encoding="utf-8", errors="replace",
    )
    for line in reversed([line.strip() for line in (result.stdout or "").splitlines() if line.strip()]):
        if line.startswith("/"):
            return line
    return path.as_posix()


def rejoin(text: str, posix_cwd: str, win_cwd: str) -> str:
    """Rewrite a leaked POSIX cwd prefix back to the Windows path.

    ``$HOME`` is handed to the double as a Windows path, so the common case
    needs no rewrite. This only catches output that bash itself normalised, for
    example ``cd``-relative paths printed back through ``pwd``.
    """
    if not posix_cwd or posix_cwd == win_cwd:
        return text
    return text.replace(posix_cwd.rstrip("/"), win_cwd.replace("\\", "/").rstrip("/"))


def as_windows(path: str) -> str:
    """Treat a value as a Windows path, guessing the drive when it was POSIX."""
    if os.name != "nt":
        return path
    if len(path) > 1 and path[1] == ":":
        return path.replace("/", "\\")
    # MSYS sometimes hands over "/c/Users/..." for a drive path.
    if path.startswith("/") and len(path) > 2 and path[2] == "/" and path[1].isalpha():
        return (path[1].upper() + ":" + path[2:]).replace("/", "\\")
    return path.replace("/", "\\")


def main() -> int:
    if os.name != "nt":
        command = [str(DOUBLE), *sys.argv[1:]]
        cwd, env, posix_cwd = os.getcwd(), dict(os.environ), ""
    else:
        bash = find_bash()
        if not bash:
            print("no Git Bash found for the fake OpenClaw CLI", file=sys.stderr)
            return 127
        cwd = as_windows(os.environ.get("HOME") or os.getcwd())
        posix_cwd = to_posix(bash, Path(cwd))
        command = [bash, to_posix(bash, DOUBLE)]
        for arg in sys.argv[1:]:
            command.append(to_posix(bash, Path(arg)) if os.path.isabs(arg) else arg)
        # HOME must stay a Windows path. The double hands values taken from
        # $HOME straight to Windows-native python (``python3 - "$path"``), which
        # would read a POSIX ``/tmp/...`` as ``\tmp\...`` and fail. Only the
        # argv above is POSIX, because bash itself resolves those.
        env = {
            **os.environ,
            "MSYS2_ARG_CONV_EXCL": "*",
            "MSYS_NO_PATHCONV": "1",
            "HOME": cwd,
            "PWD": cwd,
        }
        for key in ("FAKE_A1_ROOT", "FAKE_OPENCLAW_ROOT"):
            if env.get(key):
                env[key] = as_windows(env[key])

    result = subprocess.run(
        command, capture_output=True, env=env, cwd=cwd, encoding="utf-8", errors="replace",
    )
    stdout = result.stdout or ""
    if os.name == "nt" and stdout.strip():
        stdout = rejoin(stdout, posix_cwd, cwd)
    sys.stdout.write(stdout)
    sys.stderr.write(result.stderr or "")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
