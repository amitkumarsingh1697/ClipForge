"""How well does a model choose moments? Asks it about small made-up transcripts where the best moment is known.

    python scripts/eval_ai.py                                      the model chosen on the AI page
    python scripts/eval_ai.py claude/claude-haiku-5-5 ollama/llama3.1:8b

Uses the keys saved on the AI page of the local edition, and costs a few thousand tokens per model.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services import llm  # noqa: E402
from app.utils import runtime_settings  # noqa: E402

CASES = json.loads(Path(__file__).with_name("eval_cases.json").read_text())


def overlap(a: tuple[float, float], b: tuple[float, float]) -> float:
    """The share of both together that they have in common."""
    both = max(0.0, min(a[1], b[1]) - max(a[0], b[0]))
    return both / (max(a[1], b[1]) - min(a[0], b[0]))


def judge(case: dict, cfg: dict) -> tuple[bool, str]:
    said = [(at, case["said"][i + 1][0] - 0.5 if i + 1 < len(case["said"]) else at + 5, text)
            for i, (at, text) in enumerate(case["said"])]
    found = llm.propose_moments(said, case["title"], 2, (35, 15, 60), cfg, strategy=case["strategy"])
    if not found:
        return case["best"] is None, "found nothing"
    a, b, v = max(found, key=lambda x: x[2]["score"])
    text = f"{a:.0f}-{b:.0f} s, score {v['score']}: {v['reason']}"
    if case["best"] is None:
        return v["score"] < 5, text
    return overlap((a, b), tuple(case["best"])) >= 0.6, text


def main(names: list[str]) -> int:
    base = runtime_settings.load()
    models = [dict(zip(("llm_provider", "llm_model"), n.split("/", 1), strict=True)) | {"llm_base_url": ""} for n in names] or [{}]
    worst = 0
    for m in models:
        cfg = {**base, **m, "llm_fallback": None}
        if not llm.enabled(cfg):
            print("No AI model is chosen. Name one, such as claude/claude-haiku-5-5")
            return 2
        runs: list[llm.Run] = []
        llm.watch = runs.append
        print(f"\n{cfg['llm_provider']}/{cfg['llm_model']}")
        good = 0
        for case in CASES:
            try:
                ok, text = judge(case, cfg)
            except llm.LLMError as e:
                ok, text = False, str(e)
            good += ok
            print(f"  {'ok ' if ok else 'BAD'} {case['name']}: {text}")
        tokens = sum((r.tokens_in or 0) + (r.tokens_out or 0) for r in runs)
        cost = [r.cost_micros for r in runs]
        print(f"  {good} of {len(CASES)} right, {len(runs)} requests, {sum(r.outcome != 'ok' for r in runs)} unusable, "
              f"{tokens} tokens, {sum(r.ms for r in runs) / 1000:.0f} s, "
              + (f"${sum(cost) / 1e6:.4f}" if cost and None not in cost else "price unknown"))
        worst = max(worst, len(CASES) - good)
    return 1 if worst else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
