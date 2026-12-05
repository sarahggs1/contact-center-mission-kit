"""CLI : python -m missionkit [simulate|reports|quality|all]"""

import argparse
import json

from .call_analysis import agreement, keyword_score
from .config import ROOT, load_grid, load_missions
from .report import build_all
from .simulate import brand, simulate_all


def quality_baseline() -> dict:
    out = {}
    for mid, m in load_missions().items():
        grid = load_grid(m.grid)
        rows = [json.loads(l) for l in (ROOT / "data" / mid / "transcripts.jsonl").read_text(encoding="utf-8").splitlines()]
        preds = [keyword_score(r["transcript"], grid, brand(m)) for r in rows]
        out[mid] = agreement(preds, [r["labels"] for r in rows], grid)
    return out


def main():
    ap = argparse.ArgumentParser(prog="missionkit")
    ap.add_argument("command", choices=["simulate", "reports", "quality", "all"], nargs="?", default="all")
    cmd = ap.parse_args().command
    if cmd in ("simulate", "all"):
        for mid, n in simulate_all().items():
            print(f"simulé {mid}: {n}")
    if cmd in ("reports", "all"):
        for p in build_all():
            print("écrit", p.relative_to(ROOT))
    if cmd in ("quality", "all"):
        print(json.dumps(quality_baseline(), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
