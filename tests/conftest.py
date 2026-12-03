"""Shared fixtures: a deterministic 3-project tree with known byte sizes."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import pytest

# Fixed clock in the past: 2023-11-14T22:13:20Z. Scans receive it explicitly so age and
# stale are exact, while a CLI run using the real clock still sees old artifacts.
NOW = 1_700_000_000.0
DAY = 86400.0
OLD = NOW - 40 * DAY  # artifact build time
OLDER = NOW - 50 * DAY  # sources last touched before the build


@dataclass(frozen=True)
class TreeFixture:
    root: Path
    now: float
    sizes: dict[str, int]
    paths: dict[str, Path]

    def artifact(self, key: str) -> Path:
        return self.paths[key]

    def size(self, key: str) -> int:
        return self.sizes[key]


def write_file(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def set_tree_mtime(path: Path, timestamp: float) -> None:
    """Set mtime on every entry, children before parents, without following symlinks."""
    if path.is_dir() and not path.is_symlink():
        for child in path.iterdir():
            set_tree_mtime(child, timestamp)
        os.utime(path, (timestamp, timestamp))
    elif os.utime in os.supports_follow_symlinks:
        os.utime(path, (timestamp, timestamp), follow_symlinks=False)
    else:
        # Windows has no lstat-backed utime: the entry is never a symlink here anyway.
        os.utime(path, (timestamp, timestamp))


def build_tree(base: Path) -> TreeFixture:
    root = base / "projects"
    root.mkdir(parents=True)

    # --- node project: sources are recent, so its artifacts are NOT stale.
    web = root / "web-app"
    write_file(web / "package.json", 60)
    write_file(web / "src" / "index.js", 1000)
    write_file(web / "node_modules" / "a" / "index.js", 5000)
    write_file(web / "node_modules" / "a" / "package.json", 200)
    write_file(web / "node_modules" / ".bin" / "tool", 100)
    write_file(web / "dist" / "bundle.js", 3000)
    write_file(web / "coverage" / "lcov.info", 500)
    write_file(web / ".next" / "cache" / "data", 700)
    write_file(web / ".git" / "config", 50)
    write_file(web / ".git" / "objects" / "ab" / "cdef", 400)

    # --- maven project: sources older than the build, so target/ is stale.
    svc = root / "svc"
    write_file(svc / "pom.xml", 120)
    write_file(svc / "src" / "main" / "java" / "App.java", 2000)
    write_file(svc / "target" / "classes" / "App.class", 4000)
    write_file(svc / "target" / "svc-1.0.jar", 6000)

    # --- python project: stale too.
    tool = root / "py-tool"
    write_file(tool / "pyproject.toml", 80)
    write_file(tool / "app.py", 1500)
    write_file(tool / ".venv" / "lib" / "python3.12" / "site-packages" / "pkg" / "x.py", 7000)
    write_file(tool / "__pycache__" / "app.cpython-312.pyc", 900)
    write_file(tool / ".pytest_cache" / "README.md", 100)

    # --- decoy: artifact-looking directories without any project marker.
    decoy = root / "decoy"
    write_file(decoy / "node_modules" / "big.bin", 9999)
    write_file(decoy / "dist" / "x.js", 888)

    for project in (web, svc, tool):
        set_tree_mtime(project, OLDER)
    for artifact in (
        web / "node_modules",
        web / "dist",
        web / "coverage",
        web / ".next",
        svc / "target",
        tool / ".venv",
        tool / "__pycache__",
        tool / ".pytest_cache",
    ):
        set_tree_mtime(artifact, OLD)
    # web-app sources changed yesterday: its artifacts are not stale.
    for source in (web / "package.json", web / "src"):
        set_tree_mtime(source, NOW - DAY)

    sizes = {
        "web-app/node_modules": 5000 + 200 + 100,
        "web-app/dist": 3000,
        "web-app/coverage": 500,
        "web-app/.next": 700,
        "svc/target": 4000 + 6000,
        "py-tool/.venv": 7000,
        "py-tool/__pycache__": 900,
        "py-tool/.pytest_cache": 100,
    }
    paths = {key: root / key for key in sizes}
    return TreeFixture(root=root, now=NOW, sizes=sizes, paths=paths)


@pytest.fixture
def tree(tmp_path: Path) -> TreeFixture:
    # Resolved first: on Windows the temp directory can be handed out in its 8.3 short
    # form ("RUNNER~1"), while the scanner resolves every root it is given — the two
    # spellings would then never compare equal in the assertions below.
    return build_tree(tmp_path.resolve())


@pytest.fixture
def snapshot():
    """Return a function capturing (kind, size, mtime_ns) of every entry under a path."""

    def _snapshot(root: Path) -> dict[str, tuple[str, int, int]]:
        state: dict[str, tuple[str, int, int]] = {}
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            for name in [*dirnames, *filenames]:
                path = Path(dirpath) / name
                st = path.lstat()
                state[str(path.relative_to(root))] = (
                    "dir" if path.is_dir() and not path.is_symlink() else "file",
                    st.st_size,
                    st.st_mtime_ns,
                )
        return state

    return _snapshot
