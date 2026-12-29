"""core-1 type vocabulary and per-language normalization.

Vocabulary: str, bytes, bool, i64, f64, unit, any, error, fn,
list<T>, map<K,V>, set<T>, option<T>, result<T,E>, tuple<...>, iter<T>, obj:<Name>.

sig_class ids are built from these, so two functions in different languages
with the same shape land in the same class.
"""

from __future__ import annotations

from contextvars import ContextVar

#: Set only while ``normalize_decl`` runs: the type parameters in scope of the
#: declaration being normalized. ``None`` (the default) is plain ``normalize``.
_DECL: ContextVar[frozenset[str] | None] = ContextVar("_DECL", default=None)


def _obj(base: str, args: list[str], recurse) -> str:
    """``obj:<base>`` -- with its arguments (``obj:Tree<typevar:T>``) only under
    ``normalize_decl``, so function signatures keep their old normal form."""
    if _DECL.get() is None or not args:
        return f"obj:{base}"
    return f"obj:{base}<" + ",".join(recurse(a) for a in args) + ">"


def _named(name: str) -> str:
    """A bare type name: ``typevar:<T>`` when it is a type parameter of the
    declaration being normalized, else ``obj:<name>``."""
    params = _DECL.get()
    if params and name in params:
        return f"typevar:{name}"
    return f"obj:{name}"

def _split_top(s: str, sep: str) -> list[str]:
    """Split on sep, ignoring separators nested inside any bracket pair."""
    parts: list[str] = []
    depth = 0
    cur = ""
    for ch in s:
        if ch in "[<({":
            depth += 1
        elif ch in "]>)}":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


def _generic(s: str, open_ch: str, close_ch: str) -> tuple[str, list[str]] | None:
    """Return (base, args) for 'Base<a, b>' style expressions, else None."""
    if not s.endswith(close_ch) or open_ch not in s:
        return None
    base, args_s = s.split(open_ch, 1)
    return base.strip(), _split_top(args_s[: -len(close_ch)], ",")


# ---------------------------------------------------------------- python

_PY_SIMPLE = {
    "str": "str", "int": "i64", "float": "f64", "bool": "bool", "bytes": "bytes",
    "bytearray": "bytes", "None": "unit", "NoneType": "unit", "Any": "any",
    "object": "any", "any": "any", "list": "list<any>", "dict": "map<any,any>",
    "set": "set<any>", "tuple": "tuple<>", "Callable": "fn", "callable": "fn",
}

_PY_LIST = {"list", "List", "Sequence", "MutableSequence"}
_PY_MAP = {"dict", "Dict", "Mapping", "MutableMapping", "OrderedDict", "defaultdict"}
_PY_SET = {"set", "Set", "frozenset", "FrozenSet", "MutableSet"}
_PY_TUPLE = {"tuple", "Tuple"}
_PY_ITER = {
    "Iterator", "Iterable", "Generator", "AsyncIterator", "AsyncIterable", "AsyncGenerator",
}


def _py(s: str) -> str:
    s = s.strip().strip("\"'")
    if not s:
        return "any"
    if s.startswith("typing."):
        s = s[len("typing."):]
    parts = _split_top(s, "|")
    if len(parts) > 1:
        non_none = [p for p in parts if p not in ("None", "NoneType")]
        if len(non_none) == 1 and len(parts) == 2:
            return f"option<{_py(non_none[0])}>"
        return "any"
    g = _generic(s, "[", "]")
    if g:
        base, args = g
        if base.startswith("typing."):
            base = base[len("typing."):]
        if base in _PY_LIST:
            return f"list<{_py(args[0])}>"
        if base in _PY_MAP:
            k = _py(args[0]) if args else "any"
            v = _py(args[1]) if len(args) > 1 else "any"
            return f"map<{k},{v}>"
        if base in _PY_SET:
            return f"set<{_py(args[0])}>"
        if base in _PY_TUPLE:
            return "tuple<" + ",".join(_py(a) for a in args) + ">"
        if base == "Optional":
            return f"option<{_py(args[0])}>"
        if base == "Union":
            non_none = [a for a in args if a not in ("None", "NoneType")]
            if len(non_none) == 1 and len(args) == 2:
                return f"option<{_py(non_none[0])}>"
            return "any"
        if base in _PY_ITER:
            return f"iter<{_py(args[0])}>"
        if base == "Callable":
            return "fn"
        if base in ("Awaitable", "Coroutine"):
            return _py(args[-1])
        return _obj(base.rsplit('.', 1)[-1], args, _py)
    if s in _PY_SIMPLE:
        return _PY_SIMPLE[s]
    return _named(s.rsplit('.', 1)[-1])


# ---------------------------------------------------------------- ts / js

_TS_SIMPLE = {
    "string": "str", "number": "f64", "boolean": "bool", "void": "unit",
    "undefined": "unit", "null": "unit", "any": "any", "unknown": "any",
    "never": "any", "object": "any", "bigint": "i64", "symbol": "any",
    "Function": "fn",
}


def _ts(s: str) -> str:
    s = s.strip()
    if not s:
        return "any"
    parts = _split_top(s, "|")
    if len(parts) > 1:
        non_null = [p for p in parts if p not in ("null", "undefined")]
        if not non_null:
            return "unit"
        if len(non_null) == 1 and len(parts) - len(non_null) >= 1:
            return f"option<{_ts(non_null[0])}>"
        return "any"
    if s.endswith("[]"):
        return f"list<{_ts(s[:-2])}>"
    g = _generic(s, "<", ">")
    if g:
        base, args = g
        if base in ("Array", "ReadonlyArray"):
            return f"list<{_ts(args[0])}>"
        if base in ("Record", "Map", "ReadonlyMap"):
            k = _ts(args[0]) if args else "any"
            v = _ts(args[1]) if len(args) > 1 else "any"
            return f"map<{k},{v}>"
        if base in ("Set", "ReadonlySet"):
            return f"set<{_ts(args[0])}>"
        if base == "Promise":
            return _ts(args[0])
        if base in ("Partial", "Required", "Readonly"):
            return _ts(args[0])
        return _obj(base, args, _ts)
    if s in _TS_SIMPLE:
        return _TS_SIMPLE[s]
    return _named(s)


# ---------------------------------------------------------------- go

_GO_INT = {
    "int", "int8", "int16", "int32", "int64",
    "uint", "uint8", "uint16", "uint32", "uint64", "uintptr", "byte", "rune",
}


def _go(s: str | None) -> str:
    if s is None:
        return "unit"
    s = s.strip()
    if not s:
        return "unit"
    if s.startswith("*") and _DECL.get() is not None:
        # a pointer field is how Go spells "may be absent" (nil)
        return f"option<{_go(s[1:])}>"
    while s.startswith("*"):
        s = s[1:].strip()
    if s.startswith("..."):
        return f"list<{_go(s[3:])}>"
    if s == "[]byte":
        return "bytes"
    if s.startswith("[]"):
        return f"list<{_go(s[2:])}>"
    if s.startswith("map["):
        depth = 0
        for i, ch in enumerate(s[3:], start=3):
            if ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
                if depth == 0:
                    return f"map<{_go(s[4:i])},{_go(s[i + 1:])}>"
        return "map<any,any>"
    if s in ("interface{}", "any"):
        return "any"
    if s == "error":
        return "error"
    if s == "string":
        return "str"
    if s in _GO_INT:
        return "i64"
    if s in ("float32", "float64"):
        return "f64"
    if s == "bool":
        return "bool"
    if s.startswith("func"):
        return "fn"
    if s.startswith("chan ") or s.startswith("<-chan") or s.startswith("chan<-"):
        return f"obj:{s}"
    g = _generic(s, "[", "]") if _DECL.get() is not None else None
    if g and g[0].isidentifier():
        return _obj(g[0], g[1], _go)
    return _named(s)


def go_return(types: list[str]) -> str:
    """Fold a Go multi-return into one core-1 type."""
    if not types:
        return "unit"
    if len(types) == 1:
        return _go(types[0])
    if types[-1].strip() == "error":
        rest = types[:-1]
        ok = _go(rest[0]) if len(rest) == 1 else "tuple<" + ",".join(_go(t) for t in rest) + ">"
        return f"result<{ok},error>"
    return "tuple<" + ",".join(_go(t) for t in types) + ">"


# ---------------------------------------------------------------- rust

_RUST_INT = {
    "i8", "i16", "i32", "i64", "i128", "isize",
    "u8", "u16", "u32", "u64", "u128", "usize",
}
_RUST_WRAPPERS = {"Box", "Rc", "Arc", "Cell", "RefCell", "Mutex", "RwLock", "Pin"}
#: Path roots of the standard library. ``std::collections::HashMap<K, V>`` is the
#: same type as ``HashMap<K, V>``; without stripping the path it normalized to an
#: opaque ``obj:std::collections::HashMap`` (#45: generated Rust spells it so).
_RUST_STD_ROOTS = ("std::", "core::", "alloc::", "::std::", "::core::", "::alloc::")


def _rust_std_short(s: str) -> str:
    """``std::collections::HashMap<..>`` -> ``HashMap<..>``; anything else unchanged."""
    if not s.startswith(_RUST_STD_ROOTS):
        return s
    head, sep, tail = s.partition("<")
    return head.rsplit("::", 1)[-1] + sep + tail


def _rust(s: str | None) -> str:
    if s is None:
        return "unit"
    s = s.strip()
    if not s or s == "()":
        return "unit"
    while s.startswith("&"):
        s = s[1:].strip()
        if s.startswith("mut "):
            s = s[4:].strip()
        if s.startswith("'"):  # lifetime
            s = s.split(None, 1)[1] if " " in s else ""
            s = s.strip()
    if not s:
        return "any"
    for prefix in ("dyn ", "impl "):
        if s.startswith(prefix):
            trait = s[len(prefix):].strip()
            base = trait.split("<")[0].split("(")[0].strip()
            if base in ("Fn", "FnMut", "FnOnce"):
                return "fn"
            return f"obj:{base}"
    if s.startswith(("Fn(", "FnMut(", "FnOnce(", "fn(")):
        return "fn"
    s = _rust_std_short(s)
    g = _generic(s, "<", ">")
    if g:
        base, args = g
        args = [a for a in args if not a.startswith("'")]  # drop lifetimes
        if base in _RUST_WRAPPERS:
            return _rust(args[0]) if args else "any"
        if base in ("Vec", "VecDeque"):
            return f"list<{_rust(args[0])}>"
        if base in ("HashMap", "BTreeMap"):
            k = _rust(args[0]) if args else "any"
            v = _rust(args[1]) if len(args) > 1 else "any"
            return f"map<{k},{v}>"
        if base in ("HashSet", "BTreeSet"):
            return f"set<{_rust(args[0])}>"
        if base == "Option":
            return f"option<{_rust(args[0])}>"
        if base == "Result":
            ok = _rust(args[0]) if args else "any"
            err = _rust(args[1]) if len(args) > 1 else "error"
            return f"result<{ok},{err}>"
        if base == "Cow":
            return _rust(args[0]) if args else "any"
        return _obj(base, args, _rust)
    if s in ("String", "str", "char"):
        return "str"
    if s in _RUST_INT:
        return "i64"
    if s in ("f32", "f64"):
        return "f64"
    if s == "bool":
        return "bool"
    return _named(s)


# ------------------------------------------------------- table-driven (profiles)

# Languages added via declarative profiles register a normalization table here
# instead of writing a per-language function. The table vocabulary:
#   simple:         {"String": "str", ...} exact-match spellings
#   list_bases / map_bases / set_bases / optional_bases / iter_bases /
#   fn_bases / unwrap_bases:  generic base names per core-1 container
#   generic:        ["<", ">"] bracket pair for generics
#   array_suffix:   e.g. "[]" -> list<T>  ("byte[]" checked in simple first)
#   strip_prefixes: leading spellings that carry no type information and are
#                   removed before every other rule, e.g. C's ["const ",
#                   "struct "] so `const struct Rect *` reaches `Rect *`.
#                   Absent (the default) means nothing is stripped.
#   unannotated:    core-1 type when no annotation is present
_TYPE_TABLES: dict[str, dict] = {}
_FIXED_TYPES: dict[str, str] = {}


def register_table(language: str, table: dict) -> None:
    _TYPE_TABLES[language] = table


def register_fixed(language: str, value: str) -> None:
    """Every type in this language normalizes to one core-1 type (bash pattern)."""
    _FIXED_TYPES[language] = value


def _table(s: str, table: dict) -> str:
    s = s.strip()
    for prefix in table.get("strip_prefixes", ()):
        while s.startswith(prefix):
            s = s[len(prefix):].strip()
    if not s:
        return table.get("unannotated", "any")
    nullable = table.get("nullable_prefix")
    if nullable and s.startswith(nullable):
        return f"option<{_table(s[len(nullable):], table)}>"
    simple = table.get("simple", {})
    key = s.lower() if table.get("case_insensitive") else s
    if key in simple:
        return simple[key]
    suffix = table.get("array_suffix")
    if suffix and s.endswith(suffix):
        return f"list<{_table(s[: -len(suffix)], table)}>"
    open_ch, close_ch = table.get("generic", ["<", ">"])
    g = _generic(s, open_ch, close_ch)
    if g:
        base, args = g
        short = base.rsplit(".", 1)[-1]
        if short in table.get("fn_bases", ()):
            return "fn"
        if short in table.get("list_bases", ()):
            return f"list<{_table(args[0], table) if args else 'any'}>"
        if short in table.get("map_bases", ()):
            k = _table(args[0], table) if args else "any"
            v = _table(args[1], table) if len(args) > 1 else "any"
            return f"map<{k},{v}>"
        if short in table.get("set_bases", ()):
            return f"set<{_table(args[0], table) if args else 'any'}>"
        if short in table.get("optional_bases", ()):
            return f"option<{_table(args[0], table) if args else 'any'}>"
        if short in table.get("iter_bases", ()):
            return f"iter<{_table(args[0], table) if args else 'any'}>"
        if short in table.get("unwrap_bases", ()):
            return _table(args[0], table) if args else "any"
        return _obj(short, args, lambda a: _table(a, table))
    short = s.rsplit(".", 1)[-1]
    if short in simple:
        return simple[short]
    if short in table.get("fn_bases", ()):
        return "fn"
    if short in table.get("list_bases", ()):
        return "list<any>"
    if short in table.get("map_bases", ()):
        return "map<any,any>"
    if short in table.get("set_bases", ()):
        return "set<any>"
    if short in table.get("iter_bases", ()):
        return "iter<any>"
    return _named(short)


# ---------------------------------------------------------------- entry

_LANG_FNS = {
    "python": _py,
    "javascript": _ts,
    "typescript": _ts,
    "tsx": _ts,
    "go": _go,
    "rust": _rust,
}


# A normalized core-1 type may only contain these characters. Anything the
# per-language mappers leak that violates this (multi-line real-world generics,
# lifetimes, stray fragments) is not a usable type → collapse to `any`.
_CORE1_ALLOWED = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_<>,:")


def _is_clean_core1(t: str) -> bool:
    return all(ch in _CORE1_ALLOWED for ch in t)


def normalize(raw: str | None, language: str) -> str:
    """Normalize a raw source-language type string into the core-1 vocabulary."""
    if language == "bash":
        return "str"
    if language in _FIXED_TYPES:
        return _FIXED_TYPES[language]
    if language in _TYPE_TABLES:
        table = _TYPE_TABLES[language]
        if raw is None:
            return table.get("unannotated", "any")
        result = _table(" ".join(raw.split()), table)
        return result if _is_clean_core1(result) else "any"
    fn = _LANG_FNS.get(language)
    if fn is None:
        return "any"
    if raw is None:
        # no annotation: dynamic languages → any; typed languages → unit (no return)
        return "any" if language in ("python", "javascript", "typescript", "tsx") else "unit"
    # collapse whitespace so multi-line real-world types normalize as one line
    result = fn(" ".join(raw.split()))
    # guard: any residue outside the core-1 grammar makes the type unusable downstream
    return result if _is_clean_core1(result) else "any"


def normalize_decl(raw: str | None, language: str, type_params=()) -> str:
    """Normalize the type of a field in a data-structure declaration (#44).

    The same mapping as ``normalize``, with three differences that only matter
    inside a declaration, so function signatures (and the signature classes
    built from them) are unchanged:

    - a name in ``type_params`` becomes ``typevar:<T>`` instead of ``obj:<T>``;
    - a user generic keeps its arguments: ``obj:Tree<typevar:T>``, not ``obj:Tree``;
    - a Go pointer is ``option<T>``: a field holding ``*T`` is how Go says
      "may be absent".
    """
    token = _DECL.set(frozenset(type_params))
    try:
        return normalize(raw, language)
    finally:
        _DECL.reset(token)
