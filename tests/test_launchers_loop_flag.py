"""Every Windows uvicorn launcher must pin SelectorEventLoop (A-04).

The uvicorn default on Windows (ProactorEventLoop) permanently closes the
listening socket when a client resets during accept (WinError 64), leaving
a zombie API process. Any launch line for ``api.main:app`` in the canonical
launchers/docs must carry ``--loop asyncio:SelectorEventLoop``.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FLAG = "--loop asyncio:SelectorEventLoop"
# Process-matcher lines (stop_dashboard) mention the pattern but do not launch.
_NON_LAUNCH = ("CommandLine", "-like")


def _launch_lines(path: Path):
    if not path.exists():
        return []
    bad = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
        if "uvicorn api.main:app" in line and not any(x in line for x in _NON_LAUNCH):
            if FLAG not in line:
                bad.append(f"{path.relative_to(ROOT)}:{lineno}: {line.strip()}")
    return bad


def test_all_launchers_use_selector_loop():
    targets = (
        list(ROOT.glob("*.bat")) + list(ROOT.glob("*.cmd")) + list(ROOT.glob("*.ps1"))
        + [ROOT / "README.md", ROOT / "edgefinder-clone" / "run_edgefinder.bat"]
    )
    offenders = [line for path in targets for line in _launch_lines(path)]
    assert not offenders, "uvicorn launch lines without SelectorEventLoop:\n" + "\n".join(offenders)
