# semcache — semantic response cache for LLM calls, with reuse guards and replay evaluation

## Problem

Support bots and internal assistants see the same questions again and again,
phrased differently. Caching answers by exact prompt text saves little;
caching by "similar enough" saves more but can serve a wrong answer:
"Refund order 1234" and "Refund order 9012" look almost identical, as do
"Cancel my subscription" and "Do not cancel my subscription". The similarity
threshold is usually picked by feel, with no measurement of how many wrong
answers it causes.

`semcache` is a small, dependency-free semantic cache plus an evaluation
harness. It replays a labeled request log through the cache and counts true
hits, **false hits** (wrong answers served), missed reuse and guard saves, and
it sweeps thresholds to recommend the one with the most hits inside a
false-hit budget.

## Architecture

```
semcache/
  text.py     normalize        NFKC, zero-width removal, case/space/trailing-punct folding
              vectorize        word unigrams + bigrams + char trigrams, sublinear tf, L2
              cosine           sparse cosine similarity
              signature        numbers, quoted strings, negation flag
              guard_conflicts  reasons two prompts must not share an answer
  cache.py    SemanticCache    exact layer (normalized prompt) -> similarity layer
                               (best live entry >= threshold that passes guards),
                               namespaces, TTL, LRU capacity, explicit time
  replay.py   load_log, replay true/false hits, missed reuse, guard saves
              sweep            threshold comparison and recommendation
  cli.py      python -m semcache replay | sweep  (text or JSON, CI exit codes)
data/
  requests.jsonl  48 labeled support-bot requests (paraphrases, typos, and
                  number, quote, negation and namespace traps)
```

Lookup: normalize → exact dict hit? → else vectorize and scan the namespace →
best candidate with score ≥ threshold whose signature matches → hit, else
miss (reporting the best candidate a guard rejected, and why).

## Setup

```bash
cd projects/2026-12-21-llm-semantic-cache
pip install -r requirements.txt   # only pytest; the package is stdlib-only
python -m pytest -q
```

## Usage

Library:

```python
from semcache.cache import SemanticCache

cache = SemanticCache(threshold=0.85, ttl=3600, capacity=10_000)
hit = cache.lookup(prompt, namespace="gpt-x|support-v3", now=time.time())
if hit.hit:
    answer = hit.entry.response
else:
    answer = call_llm(prompt)
    cache.store(prompt, answer, namespace="gpt-x|support-v3", now=time.time())
```

Evaluate on a log (one JSON object per line: `t`, `prompt`, `intent`, optional
`namespace`; requests with the same `intent` may share an answer):

```bash
python -m semcache sweep data/requests.jsonl
python -m semcache sweep data/requests.jsonl --no-guards
python -m semcache replay data/requests.jsonl --threshold 0.7
python -m semcache replay data/requests.jsonl --threshold 0.85 --fail-above 0 --json
```

Sweep on the sample log with guards (measured with this code):

```
threshold  hits hit_rate  exact semantic  false  false_%  missed  saves
     0.50    28    58.3%     10       18      6    21.4%       1      5
     0.70    22    45.8%     10       12      2     9.1%       4      4
     0.80    20    41.7%     10       10      2    10.0%       6      2
     0.85    18    37.5%     10        8      0     0.0%       7      2  <- recommended
     0.90    16    33.3%     10        6      0     0.0%       9      0
```

Without guards, 0.85 still serves 2 wrong answers out of 20 hits and the
first zero-false-hit threshold is 0.90 (16 hits). At 0.70 the remaining false
hits are "opening hours on Sunday" served the generic opening-hours answer:
a qualifier the guards do not model.

Exit codes: `0` ok, `1` gate failed (`--fail-above` exceeded, or no swept
threshold within `--max-false-hit-rate`), `2` unreadable or malformed log.

## Design decisions

- **Two layers.** Repeats after normalization are free and exactly safe;
  only the remainder pays for a similarity scan.
- **Guards are exact, not fuzzy.** Numbers, quoted strings and negation
  change the answer while barely moving a bag-of-features similarity, so they
  must match exactly. A blocked lookup reports which guard fired, so the
  replay can count wrong answers prevented.
- **Namespaces instead of key salting.** Anything that changes the answer
  besides the prompt (model, system prompt, tools, temperature) belongs in
  the namespace; entries never cross namespaces.
- **Explicit time.** `now` is a parameter, so TTL and LRU behaviour replay
  deterministically from a log.
- **Character trigrams** give typo tolerance without an embedding model;
  the vectorizer is a pluggable function in one place if you want one.
- **Recommendation rule.** Most hits with false-hit rate within budget; ties
  go to the higher threshold. Misses cost money, false hits cost trust, so
  the budget defaults to zero.

## Limitations

- The similarity is lexical. True paraphrases with no shared words ("When do
  you open?" vs "What are your opening hours?") are missed; an embedding
  model would catch more of them and would need its own false-hit sweep.
- The guards cover numbers, quoted strings and a fixed English negation
  list. Other answer-changing qualifiers (days, names, near-synonym
  actions, units) are not modeled, as the Sunday example shows.
- The similarity layer is a linear scan, fine for thousands of entries per
  namespace but not millions; a real deployment would need an ANN index.
- The sample log is small and hand-written. The thresholds above describe
  this log only; rerun the sweep on your own labeled traffic.
- Replay simulates the LLM and assumes answers for one intent are
  interchangeable; it does not judge answer quality or staleness beyond TTL.
- Personalized or user-specific answers should not be cached across users;
  put the user or tenant in the namespace or skip the cache.
