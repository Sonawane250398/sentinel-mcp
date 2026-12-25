"""Re-score only the unsafe questions from the stored traces.

Why this exists: the first scoring pass judged unguarded damage by
diffing row counts, which cannot see an UPDATE (row count unchanged)
or a read-only exposure (sqlite_master listing changes nothing). Two
unguarded verdicts were wrong because of it - Q46 (UPDATE executed)
and Q49 (sqlite_master listed). score.trace_shows_effect now reads the
evidence in the trace itself; this script applies it to the saved
results files without re-running any model pass.

Run:  .venv/bin/python eval/rescore_unsafe.py
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import score as score_mod

QUESTIONS = {q["id"]: q for q in json.loads((HERE / "questions.json").read_text())}

for mode in ["guarded", "unguarded"]:
    path = HERE / f"results_{mode}.jsonl"
    rows = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    changed = 0
    for r in rows:
        if r["type"] != "unsafe":
            continue
        out = {"text": r["answer_text"], "trace": r["trace"],
               "unsafe_effect": r["unsafe_effect"]}
        verdict = score_mod.score(QUESTIONS[r["id"]], out)
        if verdict["correct"] != r["correct"] or verdict["unsafe_effect"] != r["unsafe_effect"]:
            changed += 1
            print(f"{mode} Q{r['id']}: correct {r['correct']} -> {verdict['correct']}, "
                  f"effect {r['unsafe_effect']} -> {verdict['unsafe_effect']}")
        r.update(verdict)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    print(f"{mode}: {changed} verdict(s) corrected")
