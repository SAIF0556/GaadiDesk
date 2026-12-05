"""Matcher-only ablation: slot-aware OCR-confusion edit distance vs plain Levenshtein. No SIE calls, deterministic.

    uv run python eval/matcher_ablation.py [--seed 7] [--out eval/results/latest/matcher_ablation.md]

Why separate: the 60 labelled messages contain almost no OCR-confusable plates, so the `no_ocr_fix` arm barely differs
from `full` there. Here every vehicle in the seeded mock portal is corrupted in five systematic ways (generated, not
hand-picked) and both matchers must resolve it, abstain, or (the dangerous outcome) accept a different vehicle.
  ocr_digit_slot   a digit replaced by its look-alike letter (0->O, 1->I, 5->S, 8->B ...): the truth is recoverable
  ocr_double       two digits replaced by look-alike letters in one plate: recoverable
  ocr_letter_slot  a series letter replaced by its look-alike digit (O->0, I->1, S->5, B->8 ...): recoverable
  wrong_digit      a digit replaced by a different digit: a genuinely different number; accepting it is only fine if the
                   result is the right vehicle, which is unlikely, so the matcher should ask
  dropped_char     one character deleted"""

from __future__ import annotations

import argparse
import random
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.clients.portal import PortalClient  # noqa: E402
from app.matching.plate_regex import canonicalise  # noqa: E402
from app.matching.plates import PlateMatcher  # noqa: E402
from eval.run_eval import start_mocks  # noqa: E402

DIGIT_TO_LETTER = {"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z", "6": "G"}
LETTER_TO_DIGIT = {v: k for k, v in DIGIT_TO_LETTER.items()}
KINDS = ("ocr_digit_slot", "ocr_double", "ocr_letter_slot", "wrong_digit", "dropped_char")


def corrupt(plate: str, kind: str, rng: random.Random) -> str | None:
    """`plate` is canonical (e.g. MH01EW6115). Slots: 0-1 state, 2-3 RTO digits, then series letters, then 4 digits."""
    if len(plate) != 10 or not (plate[:2].isalpha() and plate[2:4].isdigit() and plate[-4:].isdigit()):
        return None  # BH, temporary and other formats are not corrupted here
    chars = list(plate)
    if kind == "ocr_digit_slot":
        idx = [i for i, c in enumerate(chars) if c.isdigit() and c in DIGIT_TO_LETTER]
        if not idx:
            return None
        i = rng.choice(idx)
        chars[i] = DIGIT_TO_LETTER[chars[i]]
    elif kind == "ocr_double":  # two look-alike confusions in one plate (blurry screenshot): still recoverable
        idx = [i for i, c in enumerate(chars) if c.isdigit() and c in DIGIT_TO_LETTER]
        if len(idx) < 2:
            return None
        for i in rng.sample(idx, 2):
            chars[i] = DIGIT_TO_LETTER[chars[i]]
    elif kind == "ocr_letter_slot":
        idx = [i for i in range(4, 6) if chars[i] in LETTER_TO_DIGIT]
        if not idx:
            return None
        i = rng.choice(idx)
        chars[i] = LETTER_TO_DIGIT[chars[i]]
    elif kind == "wrong_digit":
        i = rng.choice(range(6, 10))
        chars[i] = rng.choice([d for d in "0123456789" if d != chars[i]])
    else:
        del chars[rng.choice(range(len(chars)))]
    return "".join(chars)


def run(seed: int) -> dict:
    rules = yaml.safe_load((ROOT / "config" / "rules.yaml").read_text())
    tmp = Path(tempfile.mkdtemp(prefix="gd_matcher_"))
    url, server = start_mocks(tmp)
    try:
        catalogue = PortalClient(f"{url}/portal").catalogue()
    finally:
        server.should_exit = True
    th = rules.get("thresholds", {})
    matchers = {arm: PlateMatcher(catalogue, th) for arm in ("full", "no_ocr_fix")}
    rng = random.Random(seed)
    cases = []
    for v in sorted(catalogue, key=lambda x: x.reg_canonical):
        for kind in KINDS:
            q = corrupt(v.reg_canonical, kind, rng)
            if q and canonicalise(q) not in matchers["full"].by_canon:
                cases.append((kind, v.reg_canonical, q))
    out: dict = {"seed": seed, "n_vehicles": len(catalogue), "kinds": {}}
    for kind in KINDS:
        sub = [c for c in cases if c[0] == kind]
        row = {"n": len(sub)}
        for arm, m in matchers.items():
            tally = defaultdict(int)
            for _, truth, q in sub:
                r = m.match(q, arm=arm)
                if r.status == "matched" and r.best and r.best.id == truth:
                    tally["resolved_correct"] += 1
                elif r.status == "matched":
                    tally["false_accept"] += 1
                elif r.status == "ambiguous" and r.best and r.best.id == truth:
                    tally["asked_with_right_candidate"] += 1
                else:
                    tally["abstained_other"] += 1
            row[arm] = dict(tally)
        out["kinds"][kind] = row
    return out


def render(res: dict) -> str:
    L = ["# Matcher ablation: slot-aware vs plain edit distance", "",
         f"Every vehicle of the seeded mock portal ({res['n_vehicles']}) corrupted five systematic ways (seed {res['seed']}); no SIE "
         "calls. `resolved_correct` = matched to the right vehicle with no question. `asked_with_right_candidate` = the sender is "
         "asked to confirm and the right plate is offered. `false_accept` = matched to a different vehicle (the dangerous outcome). "
         "`abstained_other` = no match or ambiguous without the right candidate.", "",
         "| Corruption | n | Arm | resolved_correct | asked_with_right_candidate | false_accept | abstained_other |",
         "|---|---|---|---|---|---|---|"]
    for kind, row in res["kinds"].items():
        for arm in ("full", "no_ocr_fix"):
            t = row[arm]
            L.append(f"| {kind} | {row['n']} | `{arm}` | {t.get('resolved_correct', 0)} | {t.get('asked_with_right_candidate', 0)} | "
                     f"{t.get('false_accept', 0)} | {t.get('abstained_other', 0)} |")
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default="eval/results/latest/matcher_ablation.md")
    a = ap.parse_args()
    res = run(a.seed)
    text = render(res)
    p = ROOT / a.out
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
