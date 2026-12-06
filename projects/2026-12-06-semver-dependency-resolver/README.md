# depsolve — SemVer range parser and backtracking dependency resolver

## Problem

Package managers have to turn a manifest such as `{"webframe": ">=2.3", "authlib": "^1.0"}`
into one concrete version per package, where every dependency range in the
selected graph holds at the same time. The newest version of each package is
often not a valid answer: here the newest `webframe` needs `httpcore` 3, while
`authlib` caps `httpcore` below 3, so the resolver has to step back to an older
`webframe`. When no answer exists, a bare "resolution failed" is useless; the
user needs to see which requirements collide.

`depsolve` is a small, dependency-free implementation of that problem: SemVer
parsing and ordering, npm/cargo-style range expressions, a backtracking
resolver, lockfile output and a CLI.

## Architecture

```
depsolve/
  version.py     Version: SemVer 2.0.0 parse, precedence (prereleases, build metadata ignored)
  constraint.py  Constraint: ^ ~ >= > <= < = x-ranges, comma/space AND, || OR -> primitive bounds
  resolver.py    Resolver: depth-first search with backtracking, lockfile preference,
                 step budget, deepest-conflict explanation, Resolution.lockfile()
  registry.py    JSON loaders for registry, manifest and lockfile, with validation errors
  cli.py         `resolve`, `versions`, `tree` subcommands
data/
  registry.json           8 packages, forces one backtrack, includes a prerelease
  manifest.json           a resolvable project
  conflict_manifest.json  an unsatisfiable project (httpcore ^3 vs authlib's <3)
  old_lock.json           a stale lockfile used to test "minimal upgrade"
  expected_lock.json      the lockfile `resolve` produces for manifest.json
```

Search loop, per step:

1. Among packages that are required but not yet selected, pick the one with the
   fewest candidate versions left (most constrained first).
2. Try candidates newest first; a version pinned in the given lockfile goes first.
3. Skip a candidate whose own dependency ranges reject an already-selected version.
4. Recurse; if every candidate fails, backtrack. The conflict seen at the
   greatest search depth is kept and reported if the whole search fails.

## Setup

```bash
cd projects/2026-12-06-semver-dependency-resolver
python -m pip install -r requirements.txt   # pytest only; the package is stdlib-only
python -m pytest -q
```

## Usage

```bash
# Resolve and print a lockfile (stderr shows steps and backtracks)
python -m depsolve resolve data/registry.json data/manifest.json
# resolved 8 packages in 10 steps (1 backtracks)

# Keep the versions from an existing lockfile wherever they are still valid
python -m depsolve resolve data/registry.json data/manifest.json --lock data/old_lock.json

# Explain an unsatisfiable manifest (exit code 2)
python -m depsolve resolve data/registry.json data/conflict_manifest.json
# cannot select a version of 'httpcore': no version satisfies all requirements
#   - requires ^3 (from <root>)
#   - requires >=2.2.0 <3.0.0 (from authlib@1.2.0)

# Which versions does a range match?
python -m depsolve versions data/registry.json webframe ">=2.3 || >=3.1.0-rc.0"

# Print the resolved tree
python -m depsolve tree data/registry.json data/manifest.json
```

Library use:

```python
from depsolve.constraint import Constraint
from depsolve.registry import load_registry
from depsolve.resolver import resolve

registry = load_registry("data/registry.json")
result = resolve(registry, {"webframe": Constraint.parse(">=2.3")})
print(result.lockfile())
```

## Design decisions

- **Ranges compile to primitive bounds.** Every operator (`^`, `~`, x-ranges,
  partial versions such as `<=1.2`) expands to `>=`, `>`, `<`, `<=` bounds, so
  `allows()` is one simple loop and the caret/tilde rules for `0.x` live in one place.
- **npm's prerelease rule.** A prerelease only matches when the same
  alternative names a prerelease of the same `major.minor.patch`. Without this,
  `^1.2.0` would pick up `1.3.0-beta.1` because it sorts above `1.2.0`.
- **One version per package.** Like Cargo within a major version or pip, not
  like npm's nested `node_modules`. This keeps the problem a constraint search
  rather than a tree copy.
- **Most-constrained-first.** Choosing the package with the fewest remaining
  candidates surfaces dead ends early; on the sample data the resolver needs 10
  steps and 1 backtrack.
- **Lockfile preference, not lockfile pinning.** Locked versions are tried
  first but are dropped silently when the manifest no longer allows them, which
  gives "minimal upgrade" behaviour without a separate update command.
- **Deepest conflict as the explanation.** It is a heuristic: the failure seen
  furthest into the search is usually the real collision, and it lists every
  requirement on the package with who imposed it.
- **Step budget.** Dependency resolution is NP-complete in general, so the
  search stops with a clear error after `max_steps` (100,000 by default).

## Limitations

- Plain chronological backtracking with no conflict learning (unlike PubGrub
  or a SAT solver). Pathological registries can hit the step budget; it was
  only exercised on the small graphs in `data/` and `tests/`, not benchmarked
  on real-world registries.
- The conflict explanation is one conflict, not a full proof of why no
  solution exists. With several interacting conflicts it may point at a
  symptom rather than the root cause.
- No optional or dev dependencies, features/extras, platform markers, peer
  dependencies or yanked versions.
- Range syntax covers the common npm/cargo forms; hyphen ranges (`1.2 - 2.3`)
  and Python's `~=`/`!=` are not supported.
- `--lock` reports changed packages but not packages that were removed from
  the graph.
- The registry is a local JSON file; there is no network fetching or caching.
