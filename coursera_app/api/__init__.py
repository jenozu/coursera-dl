"""REST routes under /api (roadmap 5.2, 5.3). Each module exposes ``router``.

Route functions are plain ``def`` (run in a thread pool) because they touch disk and network.
Errors are ``{"error": {"code", "message", "hint"}}``, built from ``coursera_app.errors``.
"""
