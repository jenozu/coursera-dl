# Engine cookie loader behaviour

`dl_coursera.Crawler._login` (the installed 1.0.1 loader) on one synthetic Netscape line, Python 3.11 and 3.12:

| Expiry field | Cookies loaded by the engine | `MozillaCookieJar.load(ignore_discard=True)` |
|---|---|---|
| `0` | 0 | 0 |
| blank | **0** | 1 |
| now + 1 day | 1 | 1 |
| 2001 (past) | 0 | 0 |

The engine does not pass `ignore_discard=True`, so a blank field does not work. A future expiry is required.
