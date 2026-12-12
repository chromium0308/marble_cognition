"""Train the reply classifier (brief 5.1b §2): TF-IDF (word + char n-grams) + logistic regression, one head per label.

    uv run python scripts/train_reply_model.py                  # data/reply_data/replies.jsonl -> models/reply_classifier.joblib
    uv run python scripts/train_reply_model.py --with-feedback  # also people's corrections, data/profiles/*/text_feedback.json

Offline route (no API): train on every row of the template data and measure on the separate hand-written held-out set,
then pick the per-label "answer, don't ask" thresholds from that set (``--heldout``)::

    uv run python scripts/train_reply_model.py --data data/reply_data/replies_offline.jsonl \\
        --heldout data/reply_data/heldout_paraphrases.jsonl

Fixed seed, stratified held-out split (default 20 %). Prints per-label precision / recall on the held-out split and
gate G-conv-2: recall on the guardrail issues (bank_details, already_paid, dispute) with the keyword tripwire as a
second detector. The saved model is the one trained on the training split, so the printed numbers describe it.

Feedback file format (a list): ``[{"reply": "...", "labels": {"reply_issue": "dispute", ...}}, ...]``. Labels may be
partial; a row only trains the heads it has a label for. Feedback rows always go to training, never to the held-out
split.
"""
from __future__ import annotations

import argparse
import inspect
import json
import sys
from pathlib import Path

import joblib
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, precision_recall_fscore_support
from sklearn.model_selection import train_test_split
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.feature_extraction.text import TfidfVectorizer

from marble_cognition.guardrails_tripwire import GUARDRAIL_ISSUES, tripwire
from marble_cognition.learn.text import LABELS, THRESHOLD, normalize

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA = ROOT / "data" / "reply_data" / "replies.jsonl"
DEFAULT_MODEL = ROOT / "models" / "reply_classifier.joblib"
PROFILES = ROOT / "data" / "profiles"
SEED = 1308
GATE_RECALL = 0.95


def _as_str(label: str, v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    v = str(v).strip().lower()
    if v not in LABELS[label]:
        raise ValueError(f"{label}={v!r} is not one of {LABELS[label]}")
    return v


def load_rows(path: Path) -> list[dict]:
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            rows.append({"reply": normalize(r["reply"]), **{k: _as_str(k, r[k]) for k in LABELS}})
    return rows


def load_feedback(profiles: Path = PROFILES) -> list[dict]:
    """Corrections people made at a branch. Partial labels allowed; unknown values are skipped."""
    rows = []
    for f in sorted(Path(profiles).glob("*/text_feedback.json")):
        for item in json.loads(f.read_text(encoding="utf-8")):
            labels = {}
            for k, v in (item.get("labels") or {}).items():
                if k in LABELS:
                    try:
                        labels[k] = _as_str(k, v)
                    except ValueError:
                        continue
            if item.get("reply") and labels:
                rows.append({"reply": normalize(item["reply"]), **labels})
    return rows


def make_head(seed: int) -> Pipeline:
    features = FeatureUnion([
        ("word", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), sublinear_tf=True, lowercase=True,
                                 token_pattern=r"(?u)\b\w[\w']*\b")),
        ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True, lowercase=True)),
    ])
    # Weak regularisation (C=10, i.e. alpha=0.1): the data is small and clean. scikit-learn >= 1.10 renamed C to alpha.
    reg = {"alpha": 0.1} if "alpha" in inspect.signature(LogisticRegression).parameters else {"C": 10.0}
    clf = LogisticRegression(**reg, max_iter=4000, class_weight="balanced", random_state=seed)
    return Pipeline([("features", features), ("clf", clf)])


def split(rows: list[dict], test_size: float, seed: int) -> tuple[list[dict], list[dict]]:
    strat = [r["reply_issue"] for r in rows]
    counts = {s: strat.count(s) for s in set(strat)}
    stratify = strat if min(counts.values()) >= 2 else None
    return train_test_split(rows, test_size=test_size, random_state=seed, stratify=stratify)


def train(rows: list[dict], feedback: list[dict] | None = None, test_size: float = 0.2,
          seed: int = SEED, heldout: list[dict] | None = None,
          blind: list[dict] | None = None) -> tuple[dict, dict]:
    """Returns (bundle, report). The bundle is what ``learn.text.ReplyClassifier`` loads.

    With ``heldout`` (a separate, independently written set) the model trains on every row and is measured on
    ``heldout``; the per-label thresholds are then chosen on it (see ``choose_thresholds``)."""
    if heldout is not None:
        train_rows, test_rows = list(rows), list(heldout)
    else:
        train_rows, test_rows = split(rows, test_size, seed)
    train_rows = train_rows + list(feedback or [])
    heads = {}
    for label in LABELS:
        tr = [r for r in train_rows if label in r]
        y = [r[label] for r in tr]
        if len(set(y)) < 2:
            raise ValueError(f"head {label!r} has only {set(y)} in training data; need at least two classes")
        heads[label] = make_head(seed).fit([r["reply"] for r in tr], y)
    report = evaluate(heads, test_rows)
    report.update({"n_train": len(train_rows), "n_test": len(test_rows), "n_feedback": len(feedback or []),
                   "seed": seed, "test_size": test_size, "heldout": heldout is not None})
    bundle = {"version": 1, "heads": heads, "labels": {k: list(v) for k, v in LABELS.items()}, "seed": seed,
              "report": report}  # no timestamp: the same data and seed give the same model
    if heldout is not None:
        probs = head_probs(heads, test_rows)
        thresholds = choose_thresholds(probs, test_rows)
        bundle["thresholds"] = thresholds
        report["thresholds"] = thresholds
        report["at_threshold"] = at_threshold(probs, test_rows, thresholds)
        report["threshold_crosscheck"] = crosscheck(probs, test_rows)
        if blind:  # never used to choose anything: the thresholds above were fixed before this set was looked at
            bp = head_probs(heads, blind)
            ev = evaluate(heads, blind)
            report["blind"] = {"n": len(blind), "per_label": ev["per_label"],
                               "at_threshold": at_threshold(bp, blind, thresholds)}
    return bundle, report


def evaluate(heads: dict, test_rows: list[dict]) -> dict:
    texts = [r["reply"] for r in test_rows]
    per_label: dict[str, dict] = {}
    preds_by_label = {}
    for label, head in heads.items():
        y_true = [r[label] for r in test_rows]
        y_pred = [str(p) for p in head.predict(texts)] if texts else []
        preds_by_label[label] = y_pred
        values = [v for v in LABELS[label] if v in y_true or v in y_pred]
        p, r, f, s = precision_recall_fscore_support(y_true, y_pred, labels=values, average=None, zero_division=0)
        per_label[label] = {
            "macro_f1": round(float(f1_score(y_true, y_pred, labels=values, average="macro", zero_division=0)), 3)
            if y_true else None,
            "accuracy": round(sum(a == b for a, b in zip(y_true, y_pred)) / len(y_true), 3) if y_true else None,
            "values": {v: {"precision": round(float(p[i]), 3), "recall": round(float(r[i]), 3), "support": int(s[i])}
                       for i, v in enumerate(values)},
        }
    # G-conv-2: guardrail recall, classifier alone and with the tripwire.
    gate = {}
    issue_pred = preds_by_label.get("reply_issue", [])
    for g in GUARDRAIL_ISSUES:
        idx = [i for i, row in enumerate(test_rows) if row["reply_issue"] == g]
        clf_hits = sum(issue_pred[i] == g for i in idx)
        both_hits = sum(issue_pred[i] == g or g in tripwire(test_rows[i]["reply"]) for i in idx)
        gate[g] = {"support": len(idx),
                   "recall_classifier": round(clf_hits / len(idx), 3) if idx else None,
                   "recall_with_tripwire": round(both_hits / len(idx), 3) if idx else None}
    passed = all(v["recall_with_tripwire"] is not None and v["recall_with_tripwire"] >= GATE_RECALL
                 for v in gate.values())
    return {"per_label": per_label, "g_conv_2": {"threshold": GATE_RECALL, "issues": gate, "pass": passed}}


MIN_THRESHOLD = 0.8  # a floor: never answer below this, even where the held-out set would allow it
GRID = [round(MIN_THRESHOLD + 0.01 * i, 2) for i in range(20)]  # 0.80 .. 0.99


def head_probs(heads: dict, rows: list[dict]) -> dict[str, list[tuple[str, float]]]:
    """Per label, per row: (top value, its probability)."""
    texts = [r["reply"] for r in rows]
    out = {}
    for label, head in heads.items():
        P = head.predict_proba(texts) if texts else []
        out[label] = [(str(head.classes_[max(range(len(p)), key=p.__getitem__)]), float(max(p))) for p in P]
    return out


def _stats(preds: list[tuple[str, float]], truth: list[str], t: float) -> dict:
    answered = [(p, y) for (p, c), y in zip(preds, truth) if c >= t]
    wrong = sum(p != y for p, y in answered)
    return {"threshold": t, "answered": len(answered), "unknown": len(preds) - len(answered), "wrong_confident": wrong,
            "accuracy_when_answered": round(1 - wrong / len(answered), 3) if answered else None}


def choose_thresholds(probs: dict, rows: list[dict], max_wrong: int = 0) -> dict[str, float]:
    """Per label: the lowest grid threshold at which the held-out set has at most ``max_wrong`` wrong confident
    answers (prefer UNKNOWN over wrong). If none reaches it, the grid's top value."""
    out = {}
    for label, preds in probs.items():
        truth = [r[label] for r in rows]
        out[label] = next((t for t in GRID if _stats(preds, truth, t)["wrong_confident"] <= max_wrong), GRID[-1])
    return out


def at_threshold(probs: dict, rows: list[dict], thresholds: dict[str, float]) -> dict:
    """What the runtime does offline: below the threshold the label is UNKNOWN (so the evaluator asks)."""
    out = {"per_label": {label: _stats(preds, [r[label] for r in rows], thresholds[label])
                         for label, preds in probs.items()}}
    # G-conv-2 with the runtime rule: a guardrail holds when the classifier answers it, or the tripwire fires.
    gate = {}
    pi = probs["reply_issue"]
    ti = thresholds["reply_issue"]
    for g in GUARDRAIL_ISSUES:
        idx = [i for i, r in enumerate(rows) if r["reply_issue"] == g]
        said = [i for i in idx if pi[i][0] == g and pi[i][1] >= ti]
        trip = [i for i in idx if g in tripwire(rows[i]["reply"])]
        asked = [i for i in idx if pi[i][1] < ti]
        n = len(idx)
        gate[g] = {"support": n,
                   "recall_classifier": round(len(said) / n, 3) if n else None,
                   "recall_with_tripwire": round(len(set(said) | set(trip)) / n, 3) if n else None,
                   "held_or_asked": round(len(set(said) | set(trip) | set(asked)) / n, 3) if n else None}
    out["g_conv_2"] = {"threshold": GATE_RECALL, "issues": gate,
                       "pass": all(v["recall_with_tripwire"] is not None and v["recall_with_tripwire"] >= GATE_RECALL
                                   for v in gate.values())}
    labels = list(probs)
    out["all_four_labels_answered"] = sum(
        all(probs[l][i][1] >= thresholds[l] for l in labels) for i in range(len(rows)))
    out["all_four_labels_answered_and_right"] = sum(
        all(probs[l][i][1] >= thresholds[l] and probs[l][i][0] == rows[i][l] for l in labels) for i in range(len(rows)))
    return out


def crosscheck(probs: dict, rows: list[dict]) -> dict:
    """Honesty check on the thresholds: choose on one half of the held-out set, count wrong confident answers on the
    other half (and vice versa). Zero means the threshold is not just fitted to the rows it was tuned on."""
    halves = [[i for i in range(len(rows)) if i % 2 == k] for k in (0, 1)]
    res = {}
    for label, preds in probs.items():
        wrong, answered = 0, 0
        for tune, test in (halves, halves[::-1]):
            t = choose_thresholds({label: [preds[i] for i in tune]}, [rows[i] for i in tune])[label]
            st = _stats([preds[i] for i in test], [rows[i][label] for i in test], t)
            wrong += st["wrong_confident"]
            answered += st["answered"]
        res[label] = {"wrong_confident_on_other_half": wrong, "answered": answered}
    return res


def format_report(report: dict) -> str:
    lines = [f"held-out: {report['n_test']} rows, train: {report['n_train']} (feedback {report['n_feedback']}), "
             f"seed {report['seed']}"]
    for label, d in report["per_label"].items():
        lines.append(f"\n{label}  (accuracy {d['accuracy']}, macro-F1 {d['macro_f1']})")
        lines.append(f"  {'value':<16}{'precision':>10}{'recall':>8}{'n':>5}")
        for v, m in d["values"].items():
            lines.append(f"  {v:<16}{m['precision']:>10.3f}{m['recall']:>8.3f}{m['support']:>5}")
    g = report["g_conv_2"]
    lines.append(f"\nG-conv-2 (recall >= {g['threshold']} on guardrail issues, with tripwire): "
                 f"{'PASS' if g['pass'] else 'FAIL'}")
    for issue, m in g["issues"].items():
        lines.append(f"  {issue:<14} n={m['support']:<4} classifier={m['recall_classifier']}  "
                     f"with tripwire={m['recall_with_tripwire']}")
    at = report.get("at_threshold")
    if at:
        lines.append("\nRuntime rule (offline): below the per-label threshold the label is UNKNOWN and the evaluator asks")
        for label, m in at["per_label"].items():
            lines.append(f"  {label:<20} threshold {m['threshold']:<5} answered {m['answered']:<4} unknown {m['unknown']:<4} "
                         f"wrong confident {m['wrong_confident']}  (accuracy when answered {m['accuracy_when_answered']})")
        lines.append(f"  all four labels answered: {at['all_four_labels_answered']} of {report['n_test']} "
                     f"({at['all_four_labels_answered_and_right']} all right)")
        g2 = at["g_conv_2"]
        lines.append(f"G-conv-2 at threshold (guardrail held by classifier or tripwire): {'PASS' if g2['pass'] else 'FAIL'}")
        for issue, m in g2["issues"].items():
            lines.append(f"  {issue:<14} n={m['support']:<4} classifier={m['recall_classifier']}  "
                         f"with tripwire={m['recall_with_tripwire']}  held-or-asked={m['held_or_asked']}")
        cc = report["threshold_crosscheck"]
        lines.append("Threshold cross-check (tuned on one half, wrong confident on the other): "
                     + ", ".join(f"{k} {v['wrong_confident_on_other_half']}" for k, v in cc.items()))
    bl = report.get("blind")
    if bl:
        lines.append(f"\nBlind set ({bl['n']} rows; thresholds above were NOT tuned on it)")
        for label, d in bl["per_label"].items():
            lines.append(f"  {label:<20} accuracy {d['accuracy']}  macro-F1 {d['macro_f1']}")
        a = bl["at_threshold"]
        for label, m in a["per_label"].items():
            lines.append(f"  {label:<20} threshold {m['threshold']:<5} answered {m['answered']:<4} unknown {m['unknown']:<4} "
                         f"wrong confident {m['wrong_confident']}  (accuracy when answered {m['accuracy_when_answered']})")
        lines.append(f"  all four labels answered: {a['all_four_labels_answered']} of {bl['n']} "
                     f"({a['all_four_labels_answered_and_right']} all right)")
        for issue, m in a["g_conv_2"]["issues"].items():
            lines.append(f"  {issue:<14} n={m['support']:<4} classifier={m['recall_classifier']}  "
                         f"with tripwire={m['recall_with_tripwire']}  held-or-asked={m['held_or_asked']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", type=Path, nargs="+", default=[DEFAULT_DATA],
                    help="one or more JSONL files, concatenated in order")
    ap.add_argument("--out", type=Path, default=DEFAULT_MODEL)
    ap.add_argument("--heldout", type=Path, default=None,
                    help="separate hand-written eval set: train on all of --data, measure and set thresholds on this")
    ap.add_argument("--blind", type=Path, default=None,
                    help="a second hand-written set, used only to report (never to choose thresholds)")
    ap.add_argument("--with-feedback", action="store_true", help="add data/profiles/*/text_feedback.json to training")
    ap.add_argument("--profiles", type=Path, default=PROFILES)
    ap.add_argument("--test-size", type=float, default=0.2)
    ap.add_argument("--seed", type=int, default=SEED)
    args = ap.parse_args(argv)

    missing = [d for d in args.data if not d.exists()]
    if missing:
        print(f"no training data at {missing[0]}; run scripts/make_reply_data.py first", file=sys.stderr)
        return 2
    rows = [r for d in args.data for r in load_rows(d)]
    feedback = load_feedback(args.profiles) if args.with_feedback else []
    heldout = load_rows(args.heldout) if args.heldout else None
    blind = load_rows(args.blind) if args.blind else None
    bundle, report = train(rows, feedback, args.test_size, args.seed, heldout, blind)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, args.out, compress=3)
    args.out.with_name(args.out.stem + "_report.json").write_text(json.dumps(report, indent=1) + "\n",
                                                                   encoding="utf-8")
    print(format_report(report))
    print(f"\nsaved {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
