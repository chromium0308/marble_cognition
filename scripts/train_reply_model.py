"""Train the reply classifier (brief 5.1b §2): TF-IDF (word + char n-grams) + logistic regression, one head per label.

    uv run python scripts/train_reply_model.py                  # data/reply_data/replies.jsonl -> models/reply_classifier.joblib
    uv run python scripts/train_reply_model.py --with-feedback  # also people's corrections, data/profiles/*/text_feedback.json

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
from datetime import datetime, timezone
from pathlib import Path

import joblib
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import precision_recall_fscore_support
from sklearn.model_selection import train_test_split
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.feature_extraction.text import TfidfVectorizer

from marble_cognition.guardrails_tripwire import GUARDRAIL_ISSUES, tripwire
from marble_cognition.learn.text import LABELS, normalize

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
          seed: int = SEED) -> tuple[dict, dict]:
    """Returns (bundle, report). The bundle is what ``learn.text.ReplyClassifier`` loads."""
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
                   "seed": seed, "test_size": test_size})
    bundle = {"version": 1, "heads": heads, "labels": {k: list(v) for k, v in LABELS.items()}, "seed": seed,
              "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "report": report}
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


def format_report(report: dict) -> str:
    lines = [f"held-out: {report['n_test']} rows, train: {report['n_train']} (feedback {report['n_feedback']}), "
             f"seed {report['seed']}"]
    for label, d in report["per_label"].items():
        lines.append(f"\n{label}  (accuracy {d['accuracy']})")
        lines.append(f"  {'value':<16}{'precision':>10}{'recall':>8}{'n':>5}")
        for v, m in d["values"].items():
            lines.append(f"  {v:<16}{m['precision']:>10.3f}{m['recall']:>8.3f}{m['support']:>5}")
    g = report["g_conv_2"]
    lines.append(f"\nG-conv-2 (recall >= {g['threshold']} on guardrail issues, with tripwire): "
                 f"{'PASS' if g['pass'] else 'FAIL'}")
    for issue, m in g["issues"].items():
        lines.append(f"  {issue:<14} n={m['support']:<4} classifier={m['recall_classifier']}  "
                     f"with tripwire={m['recall_with_tripwire']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA)
    ap.add_argument("--out", type=Path, default=DEFAULT_MODEL)
    ap.add_argument("--with-feedback", action="store_true", help="add data/profiles/*/text_feedback.json to training")
    ap.add_argument("--profiles", type=Path, default=PROFILES)
    ap.add_argument("--test-size", type=float, default=0.2)
    ap.add_argument("--seed", type=int, default=SEED)
    args = ap.parse_args(argv)

    if not args.data.exists():
        print(f"no training data at {args.data}; run scripts/make_reply_data.py first", file=sys.stderr)
        return 2
    rows = load_rows(args.data)
    feedback = load_feedback(args.profiles) if args.with_feedback else []
    bundle, report = train(rows, feedback, args.test_size, args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, args.out)
    args.out.with_name(args.out.stem + "_report.json").write_text(json.dumps(report, indent=1) + "\n",
                                                                   encoding="utf-8")
    print(format_report(report))
    print(f"\nsaved {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
