"""Shared extraction types and file discovery."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

EXT_MAP = {
    ".py": "python",
    ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts": "typescript", ".tsx": "typescript",
    ".go": "go",
    ".rs": "rust",
    ".sh": "bash", ".bash": "bash",
}

LANG_ALIASES = {
    "py": "python", "js": "javascript", "ts": "typescript",
    "rs": "rust", "sh": "bash", "golang": "go",
}

ALL_LANGS = ["python", "javascript", "typescript", "go", "rust", "bash"]

_EXCLUDE_DIRS = {
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__",
    "target", "dist", "build", ".sca", ".pytest_cache", ".ruff_cache",
    "vendor", ".next", ".tox", "site-packages",
}

STATE_TO_TRAIT = {
    "pure": "fn",
    "reads_captured": "Fn",
    "reads_instance": "Fn",
    "mutates_captured": "FnMut",
    "mutates_instance": "FnMut",
    "consumes": "FnOnce",
}


class MissingGrammar(ModuleNotFoundError):
    """The profile's grammar package itself is absent."""


@dataclass
class RawParam:
    name: str
    raw_type: str | None = None
    default: str | None = None
    kind: str = "positional"


@dataclass
class RawDecl:
    """Language-neutral function declaration as pulled straight from source."""

    name: str
    kind: str                    # function|method|closure|lambda|script_main
    language: str
    file: str                    # path relative to project root
    start_line: int
    end_line: int
    scope_chain: list[str] = field(default_factory=list)   # all enclosing scopes
    class_chain: list[str] = field(default_factory=list)   # enclosing classes only
    params: list[RawParam] = field(default_factory=list)
    returns_raw: str | None = None
    returns_norm: str | None = None      # override when set (go multi-return, bash)
    is_async: bool = False
    doc: str | None = None
    body_text: str = ""
    calls: list[str] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    state_capture: str = "pure"
    # functions used as values (#39); left at these defaults when the
    # language's profile declares the construct absent
    decorators: list[str] = field(default_factory=list)
    parent: RawDecl | None = field(default=None, repr=False, compare=False)
    takes_fn: bool = False
    returns_fn: bool = False
    #: a method declared without a receiver (Java ``static``), so a generated
    #: skeleton takes none (#45); set only where a profile names the modifier
    static: bool = False
    #: for each ``table:<name>`` in ``calls``: where ``<name>`` is declared --
    #: ``("item", decl)``, ``("receiver", None)`` or ``("module", None)``.
    #: ``build_index`` turns it into the table's address.
    table_scopes: dict = field(default_factory=dict, repr=False, compare=False)


@dataclass
class RawFnTable:
    """A data structure holding functions, as one extractor found it (#40).

    ``members`` are references as written: a bare or dotted name, or the
    ``RawDecl`` itself (a decorated function). ``qualified`` marks names that are
    full dotted paths (packaging entry points) rather than names in scope at
    ``file``. ``build_index`` resolves them to item addresses; ``address`` is set
    when the table is not addressed by its file's module (``pyproject.toml``).
    """
    name: str
    file: str
    start_line: int
    end_line: int
    kind: str
    key_type: str | None
    members: list = field(default_factory=list)
    scope_chain: list[str] = field(default_factory=list)
    qualified: bool = False
    address: str | None = None


@dataclass
class RawType:
    """A data-structure declaration, as one extractor found it (#44).

    ``kind`` is ``record`` (``fields``) or ``variant`` (``variants``). A variant
    whose fields are ``None`` names another declared type -- a sum spelled as a
    list of types (Java's ``permits``, Python's ``Card | Cash``) -- and
    ``build_index`` takes that record's fields. Field types are raw source text
    in ``language``; ``build_index`` normalizes them. ``strict`` marks a sum the
    extractor inferred from an ordinary expression (Python's ``A | B`` is also a
    bit mask): it is kept only if every named member resolves to a record.
    """
    name: str
    kind: str
    file: str
    start_line: int
    end_line: int
    language: str
    type_params: list[str] = field(default_factory=list)
    fields: list[tuple[str, str | None]] = field(default_factory=list)
    variants: list[tuple[str, list[tuple[str, str | None]] | None]] = \
        field(default_factory=list)
    scope_chain: list[str] = field(default_factory=list)
    strict: bool = False


def _register_profiles() -> None:
    """Extend the language tables with declaratively-profiled languages."""
    from spindlebox.extract.profile_registry import all_profiles
    for prof in all_profiles().values():
        for ext in prof.extensions:
            EXT_MAP.setdefault(ext, prof.language)
        if prof.language not in ALL_LANGS:
            ALL_LANGS.append(prof.language)


_register_profiles()


def normalize_langs(langs: list[str] | None) -> list[str]:
    from spindlebox.extract.profile_registry import ISOLATED_LANGUAGES

    defaults = [name for name in ALL_LANGS if name not in ISOLATED_LANGUAGES]
    if not langs:
        return defaults
    out = []
    for lang in langs:
        lang = LANG_ALIASES.get(lang.strip().lower(), lang.strip().lower())
        if lang == "default":
            out.extend(name for name in defaults if name not in out)
            continue
        if lang not in ALL_LANGS:
            optional = any(isinstance(name, str) and name.strip().lower() in ISOLATED_LANGUAGES
                           for name in langs)
            known = ALL_LANGS if optional else defaults
            raise ValueError(f"unknown language '{lang}' (known: {known})")
        if lang not in out:
            out.append(lang)
    return out


def discover_files(root: Path, langs: list[str]) -> list[tuple[str, str]]:
    """(relative path, language) for every indexable file under root.

    Uses git's file list when root is a repo (respects .gitignore), else walks.
    """
    wanted = set(langs)
    rels: list[str] = []
    if (root / ".git").exists():
        proc = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
            cwd=root, capture_output=True, text=True,
        )
        if proc.returncode == 0:
            rels = [line for line in proc.stdout.splitlines() if line]
    if not rels:
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            parts = path.relative_to(root).parts
            if any(p in _EXCLUDE_DIRS for p in parts[:-1]):
                continue
            rels.append("/".join(parts))
    out = []
    for rel in sorted(rels):
        lang = EXT_MAP.get(Path(rel).suffix.lower())
        if lang in wanted and (root / rel).is_file():
            out.append((rel, lang))
    return out
