#!/usr/bin/env bash
# build-ok: nothing in this repository runs the whole suite; run by hand it takes minutes, and a Python without every
# declared parser reports dozens of failures that have nothing to do with the change.
# Run every test, in parts side by side, in an environment holding exactly what pyproject.toml declares.
#   tools/test_all.sh [PARTS]     default 4; the environment is kept in ~/.cache/spindlebox-test-env
set -euo pipefail
cd "$(dirname "$0")/.."
parts="${1:-4}"
env_dir="${SPINDLEBOX_TEST_ENV:-$HOME/.cache/spindlebox-test-env}"
want="$(shasum pyproject.toml | cut -d' ' -f1)"
if [ "$(cat "$env_dir/built-from" 2>/dev/null || true)" != "$want" ]; then
  python3 -m venv --clear "$env_dir"
  "$env_dir/bin/pip" install -q --disable-pip-version-check -e '.[dev]'
  "$env_dir/bin/pip" uninstall -q -y spindlebox   # keep the parsers only
  echo "$want" > "$env_dir/built-from"
fi
# Test the code in this folder. A path file, because some tests start spindlebox without our environment variables.
site="$("$env_dir/bin/python" -c 'import site; print(site.getsitepackages()[0])')"
pwd -P > "$site/spindlebox-under-test.pth"
files=()
while IFS= read -r f; do files+=("$f"); done < <(git ls-files --cached --others --exclude-standard 'tests/test_*.py')
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT
pids=()
for ((p = 0; p < parts; p++)); do
  mine=()
  for ((i = p; i < ${#files[@]}; i += parts)); do mine+=("${files[i]}"); done
  [ "${#mine[@]}" -gt 0 ] || continue
  nice -n 10 "$env_dir/bin/python" -m pytest -q -p no:cacheprovider "${mine[@]}" > "$out/$p" 2>&1 &
  pids+=("$!:$p")
done
rc=0
for entry in "${pids[@]}"; do
  if wait "${entry%%:*}"; then tail -1 "$out/${entry##*:}"; else rc=1; tail -40 "$out/${entry##*:}"; fi
done
"$env_dir/bin/ruff" check . || rc=1
[ "$rc" -eq 0 ] && echo "ALL ${#files[@]} TEST FILES PASSED, LINT CLEAN"
exit "$rc"
