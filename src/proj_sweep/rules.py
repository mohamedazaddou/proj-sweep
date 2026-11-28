"""Static knowledge: which marker files define an ecosystem, and which artifacts it leaves."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Rule:
    ecosystem: str
    markers: tuple[str, ...]
    artifacts: tuple[str, ...]


# Order matters: when two ecosystems declare the same artifact name (``build`` for node and
# gradle, ``target`` for maven and rust), the first rule wins the attribution.
RULES: tuple[Rule, ...] = (
    Rule(
        "node",
        ("package.json",),
        (
            "node_modules",
            ".next",
            ".nuxt",
            "dist",
            "build",
            "coverage",
            ".turbo",
            ".vite",
            ".parcel-cache",
        ),
    ),
    Rule("maven", ("pom.xml",), ("target",)),
    Rule("gradle", ("build.gradle", "build.gradle.kts"), ("build", ".gradle")),
    Rule(
        "python",
        ("pyproject.toml", "requirements.txt"),
        (
            ".venv",
            "__pycache__",
            ".pytest_cache",
            ".mypy_cache",
            ".ruff_cache",
            ".tox",
        ),
    ),
    Rule("rust", ("Cargo.toml",), ("target",)),
    Rule("go", ("go.mod",), ()),
)

ECOSYSTEMS: tuple[str, ...] = tuple(r.ecosystem for r in RULES)

# Every directory name this tool is ever allowed to delete.
ARTIFACT_NAMES: frozenset[str] = frozenset(name for rule in RULES for name in rule.artifacts)

# Directories discovery never descends into: build artifacts (they are the payload, and
# walking them is the expensive part), VCS metadata, and virtualenvs/vendor trees.
PRUNE_DIRS: frozenset[str] = ARTIFACT_NAMES | frozenset(
    {".git", ".hg", ".svn", ".idea", ".cache", "venv", "vendor"}
)


def markers_by_ecosystem() -> dict[str, tuple[str, ...]]:
    return {rule.ecosystem: rule.markers for rule in RULES}


def artifacts_by_ecosystem() -> dict[str, tuple[str, ...]]:
    return {rule.ecosystem: rule.artifacts for rule in RULES}


def ecosystems_for(markers_found: frozenset[str]) -> tuple[str, ...]:
    """Return the ecosystems whose marker set intersects *markers_found*, in rule order."""
    found: list[str] = []
    for rule in RULES:
        if any(marker in markers_found for marker in rule.markers):
            found.append(rule.ecosystem)
    return tuple(found)


def artifact_owner(name: str, ecosystems: tuple[str, ...]) -> str | None:
    """Attribute an artifact directory name to the first ecosystem declaring it."""
    for rule in RULES:
        if rule.ecosystem in ecosystems and name in rule.artifacts:
            return rule.ecosystem
    return None
