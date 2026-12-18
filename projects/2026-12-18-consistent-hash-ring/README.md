# hashring — compare key-placement strategies for sharded systems

## Problem

A cache cluster, a sharded database or a partitioned queue has to decide which
node owns each key. The obvious answer, `hash(key) % N`, reshuffles most keys
whenever a node is added or removed, which for a cache means a wave of misses
and for a database means a large data migration. Consistent hashing schemes
fix that, but they differ in how evenly they spread load, whether they honour
node weights, whether they give replica lists, and which changes are cheap.
Those trade-offs are easier to judge on your own node list and key sample than
from a blog post.

`hashring` implements four strategies behind one interface and measures, on a
given set of keys, how balanced each one is and how many keys move when the
cluster changes, compared with the fair-share minimum.

## Architecture

```
hashring/
  hashing.py     stable 64-bit BLAKE2b hash (Python's hash() is salted per
                 process) and a mapping to a float strictly inside (0, 1)
  strategies.py  immutable strategies sharing place / preference /
                 with_node / without_node:
                   Modulo      hash % N, the baseline
                   Ring        consistent hash ring, round(vnodes * weight)
                               points per node, binary search, replica walk
                   Rendezvous  weighted highest-random-weight, score
                               -w / ln(u), O(nodes) per key
                   Jump        Lamping-Veach jump consistent hash over list
                               position
  analysis.py    balance (load / weighted fair share, max, min, CV),
                 movement (moved keys, from->to flows, fair-share minimum,
                 excess), replica_overlap (replica sets kept after a change)
  cli.py         place, balance, compare [--json] [--max-excess]
data/
  cluster.json   4 cache nodes, cache-d at weight 2, 160 vnodes per unit weight
  keys.txt       2000 deterministic keys (user profiles, sessions, products)
```

| Strategy | Weights | Replica list | Cheap changes | Cost per lookup |
|---|---|---|---|---|
| modulo | no | no | none | O(1) |
| ring | yes (via vnode count) | yes (walk clockwise) | add or remove any node | O(log points) |
| rendezvous | yes (exact in expectation) | yes (top-k scores) | add or remove any node | O(nodes) |
| jump | no | no | add or remove the last node only | O(log nodes) |

## Setup

```bash
cd projects/2026-12-18-consistent-hash-ring
python -m pip install -r requirements.txt   # pytest only; the package is stdlib-only
python -m pytest -q                         # 50 passed
```

## Usage

```bash
python -m hashring place data/cluster.json user:00042:profile --replicas 2
# user:00042:profile	cache-d,cache-a

python -m hashring balance data/cluster.json data/keys.txt
# strategy    max/fair min/fair      cv  counts
# modulo         1.056    0.926   0.049  ... (ignores weights)
# ring           1.073    0.968   0.043  cache-a=388 cache-b=429 cache-c=387 cache-d=796
# rendezvous     1.055    0.969   0.038  cache-a=422 cache-b=414 cache-c=389 cache-d=775
# jump           1.046    0.952   0.033  ... (ignores weights)

python -m hashring compare data/cluster.json data/keys.txt --remove cache-b
# strategy     moved  moved%  minimum  excess
# modulo        1491   74.6%      515     976
# ring           429   21.4%      429       0
# rendezvous     414   20.7%      414       0
# jump          1345   67.2%      501     844

python -m hashring compare data/cluster.json data/keys.txt --add cache-e:1 \
    --strategy ring --max-excess 0.01      # exit 1 if excess movement > 1% of keys
```

On this sample, adding `cache-e` moves 16.9% of keys with the ring, 14.1% with
rendezvous and 19.9% with jump, against 81.7% for modulo. Removing the middle
node `cache-b` is where jump hash pays: every later bucket shifts and 67.2% of
keys move. Adding `cache-e` to the ring keeps 82% of two-replica sets intact
(`replica_overlap` in `analysis.py`).

Exit codes: 0 ok, 1 `--max-excess` exceeded, 2 bad input (missing file, empty
node list, unknown node).

## Design decisions

- **Stable hashing.** BLAKE2b with length-prefixed parts, so placement agrees
  across processes and machines and `("a", "bc")` never collides with
  `("ab", "c")`. A test pins one hash value to catch accidental changes.
- **Immutable strategies.** `with_node` and `without_node` return a new
  object, so before and after can be compared on the same keys without
  copying state by hand.
- **Weighted vnodes, at least one point.** A node gets
  `round(vnodes * weight)` points, never zero, so a tiny weight still owns
  some keys instead of silently disappearing.
- **Weighted rendezvous uses `-w / ln(u)`.** This gives each node a share
  proportional to its weight and only moves keys to or from the changed node.
  `unit_interval` uses 52 bits so `u` can never round to 1.0 (a test found that
  53 bits produced exactly 1.0 and a division by zero).
- **Fair-share minimum, not a theoretical bound.** `minimum` is the larger of
  keys owned by removed nodes and keys that under-loaded nodes must gain to
  reach their fair share. For removals it is a hard floor. For additions a
  strategy can move fewer keys by leaving the new node under-loaded
  (rendezvous moved 283 against a target of 333 above), which then shows in
  `balance`.
- **Weight-blind strategies are judged on equal shares.** Modulo and jump
  ignore weights, so the CLI compares them with an equal split and labels the
  row, rather than reporting them as badly unbalanced against weights they
  never read.

## Limitations

- Results describe the given key sample. 2000 keys give a rough picture;
  balance figures shift by a few percent with a different sample, and real
  traffic is skewed by hot keys, which this tool does not model (it counts
  keys, not requests or bytes).
- Ring replica lists walk distinct nodes only; there is no rack or zone
  awareness, so two replicas can land in the same failure domain.
- Rendezvous is O(nodes) per lookup. That is fine for tens of nodes and slow
  for thousands; skeleton-based variants that fix this are not implemented.
- Jump hash maps to list positions. Names are mapped by the order in
  `cluster.json`, so reordering that file changes placement.
- Maglev, multi-probe consistent hashing and bounded-load consistent hashing
  are not included.
- Single-process, in-memory analysis; there is no live membership,
  failure detection or data migration.
