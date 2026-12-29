# SPIndlebox

**Live status:** [moonsoup.github.io/spindlebox](https://moonsoup.github.io/spindlebox/) ·
MIT licensed · [sponsor](https://github.com/sponsors/moonsoup)

**The SPIndleframe indexer.** SPIndlebox indexes source code — Python,
JavaScript/TypeScript, Go, Rust, Bash, Java, C, and optionally Ruby and PHP — into an **SPI (Serialized Process Index)**: a
nested, addressable, data-driven index of recognized functions, so that:

1. **Duplicate work surfaces before it happens** — `spindlebox search <concept> --all-projects`
   answers "do I already have this?" across every indexed repo (anti-bloat).
2. **Migration scaffolding to Rust** — the SPI carries normalized
   signatures, state-capture classification (Fn/FnMut/FnOnce), and a context-normalized
   calling convention; `spindlebox generate --lang rust` emits a skeleton crate.

## The naming structure

- **SPIndleframe** — the architecture/framework: executable functions, arguments, state,
  and operation groups organized into nested addressable collections, invoked through
  positions or identifiers.
- **SPIndlebox** — this software product, implementing SPIndleframe.
- **SPI** — the Serialized Process Index each indexed project carries (`.spi/index.json`).

## The SPIndleframe model

- **Itemized functions**: each recognized function, method, closure or lambda becomes an item with a sticky
  ordinal and a hierarchical dotted address (`src.utils.io.Reader.read_lines`).
  Reindexing preserves ordinals by address within the same call-resolution
  pool. Ruby and PHP each have their own pool. The original languages share one.
  Their item and group addresses take priority. If both `app.py` and `app.php`
  define `run`, Python keeps `app.run` and PHP gets `app.run~2`.
- **Arrays as operation groups, one element type per array**: within each group, members
  are partitioned by signature class (`op_arrays`) — enforced by `spindlebox validate`.
- **Named groups resembling class members**: packages/modules/classes form the group tree.
- **Ordered pipelines**: `pipeline define` type-checks stage N → N+1 chains (direct return
  → param, or through provided/required ctx keys), records explicit data-flow edges, and
  `pipeline run` executes the chain with those edges applied.
- **Independently callable items**: `spindlebox call <addr> --ctx '{...}'` invokes Python
  items through the normalized context.
- **Compile-time validation**: schema conformance, array homogeneity, signature agreement,
  ctx type consistency — non-zero exit on violation.
- **Context normalization**: every item gets a canonical ctx-in → ctx-out adapter
  (`requires` / `provides` / `param_map` / `return_key`), making heterogeneous functions
  uniform — and mapping directly to `Vec<Box<dyn FnMut(&mut Ctx)>>` in Rust.
- **Signature classes are cross-language**: `def f(p: str) -> list[str]` (Python),
  `func F(p string) []string` (Go), `fn f(p: String) -> Vec<String>` (Rust) all share
  `sig:str->list<str>` under the core-1 type vocabulary.

## Install

```bash
pip3 install -e ".[dev]"
spindlebox install-skill        # global Claude Code skill
```

The `findexer` command remains as a permanent legacy alias (pre-rebrand name).

## Quick start

```bash
spindlebox index ~/Software/myproject     # → myproject/.spi/index.json + registry entry
spindlebox show 0-20
spindlebox search "parse" --all-projects
spindlebox deps src.utils.io.read_lines
spindlebox validate --strict
spindlebox call pure.add --ctx '{"a": 2, "b": 40}'
spindlebox generate --lang rust --out /tmp/port
spindlebox report                       # list reports; see docs/REPORTING.md
spindlebox report typing-health --format csv
```

Ruby and PHP are off by default. Run `spindlebox index . --langs default,ruby,php`
to add both, or use `--langs ruby` for Ruby alone. In Python, use
`build_index(root, langs=["default", "ruby", "php"])`. When you include either
language, the index saves the selection for later builds (including
`--with-source`) and `stale --check-new`. Pass `old_index` to reuse it in Python.

Use `--langs default` to turn both off. All languages draw from one ordinal
sequence. Removed items retire their numbers. Later additions, including
re-enabled items, get new numbers above all previous ones.

**Full guide** — every command with options and use-case examples:
[docs/guide/](docs/guide/index.md).

## Where things land

`index` writes to a **hidden** `<path>/.spi/index.json`; `generate` to
`./generated_<lang>/`; `report` to stdout unless `--out`. The full table with
exit codes is in [the housekeeping guide](docs/guide/housekeeping.md).

## Compatibility

- Legacy `.sca/index.json` indexes (pre-rebrand) load transparently; new indexes write to
  `.spi/`. Sticky ordinals survive the migration.
- Registry lives at `~/.spindlebox/registry.json` (`SPINDLEBOX_HOME` to override); a
  pre-rebrand `~/.findexer/registry.json` is migrated automatically.

## Adding a language

Input profiles describe extraction rules. Output profiles describe skeleton
generation. Some languages also need custom code. See the
[language guide](docs/guide/languages.md) for the two workflows.

## Notes & limits

- Use UTF-8 for Ruby (`.rb`) and PHP (`.php` with an opening tag).
  The index reports skipped files for missing Ruby or PHP parsers, invalid
  UTF-8, non-UTF-8 Ruby headers or PHP `declare(encoding=...)` directives,
  and group paths over 200 levels.
  For Ruby, we check the first line for a comment, or the second line
  after a shebang. We match the first case-insensitive `coding` followed by
  `:` or `=` and an encoding name, allowing whitespace around the separator
  and a quote before the name.
  This includes `encoding` and `fileencoding`. Only `UTF-8` and `UTF8` are
  accepted, in any case.
  Neither language has a runtime adapter or output backend.
  Ordinary Ruby blocks contribute to their enclosing callable. Visibility is not recorded.
  PHP namespace names qualify addresses, but call resolution does not interpret
  imports or trait composition. See [syntax evidence and coverage](docs/structure.md)
  for examples and limits.
- Iterative syntax walks can now index deeply nested expressions in existing
  languages that previously hit Python’s recursion limit.
- Bash functions are inherently one signature class (`argv → stdout/exit code`) — correct
  per the model, just degenerate.
- Untyped dynamic code normalizes to `any`, which weakens dedup value; `--strict` surfaces it.
- Grammar wheels are pinned. Grammar changes can affect extraction profiles and syntax evidence.
- Related work: Google's [Ramble](https://github.com/GoogleCloudPlatform/ramble) (SC-W '23)
  applies the same data-driven, composable-collections philosophy to HPC experiments;
  SPIndleframe applies it to function-level code structure.
