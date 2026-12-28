"""Step 6: the same cases with the AI model choosing the search. Usage: python run_agent.py TEST_FOLDER OUT MODEL:THINKING CASE..."""
import json
import shutil
import sys
from pathlib import Path

import paths  # noqa: F401
import engine
from planner import Gemini

root, out = Path(sys.argv[1]), Path(sys.argv[2])
model, thinking = sys.argv[3].split(":")
out.mkdir(parents=True, exist_ok=True)
for case in sys.argv[4:]:
    project = case.removesuffix("-original-missing") if case != "true-tie" else "garden-swapped"
    job = out / "job"
    shutil.rmtree(job, ignore_errors=True)
    p = Gemini(model, thinking)
    r = engine.run(engine.LocalStore(root / "cases" / case), project + ".kdenlive", root / f"approved/{project.split('-')[0]}-approved.mp4",
                  job, p, approve=False)
    shutil.rmtree(job, ignore_errors=True)
    s = r["searches"][0]
    names = [n for n in ("vid_", "card", "garden", "notebook", ".mp4") if n in " ".join(p.sent).lower()]
    print(f"{case} | {model} {thinking} | {r['result']} | match {s['match']} | requests {p.requests} tokens {p.tokens} "
          f"| quick checks {len(s['quick'])}, full renders {len(s['tested'])} | {r['seconds']} | real names sent: {names or 'none'}"
          f"{' | ' + s['note'] if s['note'] else ''}\n    suggested first: {s['suggested']}", flush=True)
    (out / f"{case}-{model}-{thinking}.json").write_text(json.dumps({**r, "sent_to_model": p.sent}, indent=1))
