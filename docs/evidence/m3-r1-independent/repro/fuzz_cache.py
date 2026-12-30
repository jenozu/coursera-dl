"""Mutated structure.json records must never raise. Run with PYTHONPATH=<checkout>."""
import collections
import json
import os
import random
import tempfile
import time

from coursera_app import cache

d = tempfile.mkdtemp()
os.makedirs(os.path.join(d, ".cache"))
path = os.path.join(d, ".cache", "structure.json")
junk = [None, True, 0, -1, 1e400, 10**400, "", "x", "http://[", "http://a:99999999/", "\ud800",
        "a/../b", [], {}, [[]], [None], {"a": 1}]
base = {"version": 1, "created": time.time(), "reading": False, "pages": ["c/p.html"],
        "tasks": [{"rel": "c/a.pdf", "id": "x", "url": "http://h/a"}]}
bad = collections.Counter()
rnd = random.Random(1)  # noqa: S311
def mutate(v):
    if rnd.random() < 0.15:
        return rnd.choice(junk)
    if isinstance(v, dict):
        return {k: mutate(x) for k, x in v.items() if rnd.random() > 0.03}
    if isinstance(v, list):
        return [mutate(x) for x in v]
    return v
cases = [json.dumps(mutate(base)) for _ in range(30000)]
cases += ["[" * 200000, '{"a":' * 200000, "", "\x00", "{", "NaN",
          '{"created": ' + "9" * 5000 + "}"]
for text in cases:
    with open(path, "w", encoding="utf-8", errors="surrogatepass") as f:
        f.write(text)
    try:
        cache.load_structure(d)
    except Exception as e:
        bad[type(e).__name__] += 1
        bad.setdefault("example " + type(e).__name__, 0)
        if bad["example " + type(e).__name__] == 0:
            print(type(e).__name__, "from", repr(text[:80]))
            bad["example " + type(e).__name__] = 1
failures = {k: v for k, v in bad.items() if not k.startswith("example")}
print(len(cases), "cases;", failures or "no exception")
