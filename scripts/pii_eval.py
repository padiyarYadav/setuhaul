"""PII miss eval, written to evidence/pii/. python scripts/pii_eval.py [--out evidence/pii/01-eval-misses.md]"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from evals import pii_eval  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--out", default="")
a = ap.parse_args()
md = pii_eval.to_markdown(pii_eval.run())
print(md)
if a.out:
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(md)
