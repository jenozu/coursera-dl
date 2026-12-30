"""Legacy UI smoke test for the unverified notice. Run from the repo root with PYTHONPATH=."""
import os

from streamlit.testing.v1 import AppTest

from coursera_app import download_engine

for failed in (0, 1):
    download_engine.download_course = lambda failed=failed, **kw: {
        "total_tasks": 3, "selected_tasks": 3, "succeeded": 1, "skipped": 1, "failed": failed,
        "failures": [{"file": "b.pdf", "reason": "http_404"}] * failed,
        "unverified": 1, "unverified_files": ["v.mp4"], "output_dir": "out"}
    at = AppTest.from_file(os.path.abspath("app.py"), default_timeout=30)
    at.session_state["connection"] = object()
    at.session_state["courses"] = ["slug-a"]
    at.session_state["browser_cookies"] = []
    at.run()
    next(b for b in at.button if b.label == "Download").click().run()
    print("failed =", failed, "| exceptions:", len(at.exception),
          "| info:", [i.value for i in at.info if "Unverified" in i.value],
          "| listed:", [m.value for m in at.markdown if "v.mp4" in m.value])
