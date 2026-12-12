"""Build Lychee's Option+L popular-step prior from PUBLIC web trajectories (Mind2Web train split, CC BY 4.0).

One command on a machine that can reach huggingface.co (fetches ~the Mind2Web train JSONs once, caches them, converts,
runs the pre-registered held-out-site gate POP-1, writes the prior):

    uv run --with ijson python scripts/build_population_prior.py

Other uses:
    ... build_population_prior.py --source ~/data/Mind2Web          # already downloaded (dir or .json files)
    ... build_population_prior.py --status [--show]                 # what Lychee will load, whether it's on
    ... build_population_prior.py --source tests/fixtures/population/mind2web_FICTIONAL_sample.json --out /tmp/p.json

Output: src/marble_cognition/personal/population_prior.json (the file Lychee loads; override with --out). Only counts
of (page type, previous action, next click) with site counts go in: no URLs, no typed values, no task text.
Licence: Mind2Web data is CC BY 4.0 (attribution kept in the JSON's "source"); its README asks not to redistribute
the unzipped TEST files, which this script never downloads. Offline after the first fetch; no API spend.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from marble_cognition.personal import population

HF_REPO = "osunlp/Mind2Web"
HF_TREE = f"https://huggingface.co/api/datasets/{HF_REPO}/tree/main/data/train"
HF_FILE = f"https://huggingface.co/datasets/{HF_REPO}/resolve/main/{{path}}"
CACHE = Path.home() / ".cache" / "lychee" / "mind2web"
SOURCE = {"name": "Mind2Web train split", "url": f"https://huggingface.co/datasets/{HF_REPO}",
          "code": "https://github.com/OSU-NLP-Group/Mind2Web",
          "licence": "CC BY 4.0 (dataset); MIT (code)",
          "attribution": "Deng et al., Mind2Web: Towards a Generalist Agent for the Web, NeurIPS 2023"}


def _get(url: str) -> urllib.request.Request:
    req = urllib.request.Request(url, headers={"User-Agent": "lychee-population-prior"})
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    if token:  # only if the owner set one; never stored
        req.add_header("Authorization", f"Bearer {token}")
    return req


def fetch(cache: Path, max_files: int | None) -> list[Path]:
    cache.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(_get(HF_TREE), timeout=60) as r:
            listing = json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"Could not list {HF_TREE}: HTTP {e.code}. If the dataset asks you to accept terms, do that at "
                 f"{SOURCE['url']} and set HF_TOKEN, or download it yourself and pass --source <dir>.")
    except OSError as e:
        sys.exit(f"Could not reach huggingface.co ({e}). Download {SOURCE['url']} yourself and pass --source <dir>.")
    paths = sorted(x["path"] for x in listing if x.get("type") == "file" and x["path"].endswith(".json"))
    if max_files:
        paths = paths[:max_files]
    out = []
    for i, path in enumerate(paths, 1):
        dest = cache / Path(path).name
        if not dest.exists():
            print(f"[fetch {i}/{len(paths)}] {path}", flush=True)
            tmp = dest.with_suffix(".part")
            with urllib.request.urlopen(_get(HF_FILE.format(path=path)), timeout=600) as r, open(tmp, "wb") as f:
                while chunk := r.read(1 << 20):
                    f.write(chunk)
            tmp.replace(dest)
        out.append(dest)
    return out


def source_files(source: Path) -> list[Path]:
    if source.is_file():
        return [source]
    train = source / "data" / "train"
    root = train if train.is_dir() else source
    return sorted(p for p in root.rglob("*.json") if "test" not in p.name)


def tasks(path: Path):
    """Stream task records from one Mind2Web JSON (a list of tasks). Uses ijson when installed (low memory)."""
    try:
        import ijson  # type: ignore
    except ImportError:
        ijson = None
    with open(path, "rb") as f:
        if ijson is not None:
            yield from ijson.items(f, "item", use_float=True)
        else:
            yield from json.load(f)


def build(files: list[Path], min_sites: int) -> dict:
    train, held, everything, fictional, n_tasks = [], [], [], False, 0
    started = time.time()
    for path in files:
        for task in tasks(path):
            fictional = fictional or bool(task.get("_fictional"))
            site = str(task.get("website") or "")
            out = population.from_mind2web(task, keep_controls=population.held_out(site))
            if out is None:
                continue
            n_tasks += 1
            (held if population.held_out(site) else train).append(out)
            everything.append({"site": out["site"], "steps": [{k: v for k, v in s.items() if k != "controls"}
                                                               for s in out["steps"]]})
        print(f"[convert] {path.name}: {n_tasks} tasks so far ({time.time() - started:.0f}s)", flush=True)
    gate_prior = {"version": population.VERSION, "contexts": population.learn(train, min_sites)}
    gate = population.evaluate(gate_prior, held)
    gate.update({"train_sites": len({t["site"] for t in train}), "held_out_sites": len({t["site"] for t in held}),
                 "split": "sha1(website) mod 5 == 0 held out", "min_sites": min_sites})
    gate["pass"] = gate["correct"] > gate["baseline_correct"]
    prior = {"version": population.VERSION, "sample_only": fictional,
             "note": ("FICTIONAL fixture: numbers are not results." if fictional else
                      "Counted from public Mind2Web train trajectories. Clicks only; no URLs or typed values."),
             "source": {"name": "FICTIONAL fixture"} if fictional else
             {**SOURCE, "tasks": n_tasks, "sites": len({t["site"] for t in everything})},
             "min_sites": min_sites, "built": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "gate": gate,
             "contexts": population.learn(everything, min_sites)}
    return prior


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", type=Path, help="Mind2Web dir (with data/train) or .json file(s); default: fetch")
    ap.add_argument("--out", type=Path, default=population.PRIOR_PATH)
    ap.add_argument("--cache", type=Path, default=CACHE)
    ap.add_argument("--min-sites", type=int, default=population.MIN_SITES)
    ap.add_argument("--max-files", type=int, default=None, help="fetch/convert only the first N files (a quick try)")
    ap.add_argument("--status", action="store_true", help="print what Lychee will load and exit")
    ap.add_argument("--show", action="store_true", help="with --status: the top popular click per page type")
    args = ap.parse_args(argv)
    if args.status:
        print(population.status(Path.home() / ".marble" / "personal", args.out))
        if args.show:
            prior = population.load(args.out)
            for ctx, found in sorted(population._contexts(prior).items()):
                pt, prev = ctx.split("||", 1)
                if prev in (population.ARRIVE, population.ANY):
                    hit = population.lookup(prior, pt, prev)
                    top = f"click {hit[1]['role']} '{hit[1]['name']}' ({hit[1].get('sites')} sites)" if hit else "-"
                    print(f"  {pt:15} after {prev:7} -> {top}")
        return 0
    files = source_files(args.source) if args.source else fetch(args.cache, args.max_files)
    if args.source and args.max_files:
        files = files[:args.max_files]
    if not files:
        sys.exit("No Mind2Web .json files found.")
    prior = build(files, args.min_sites)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(prior, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    g = prior["gate"]
    print(f"[write] {args.out}: {population.size(prior)} steps in {len(prior['contexts'])} contexts")
    print(f"[gate POP-1] held-out sites {g['held_out_sites']}, steps {g['steps']}: top-1 accuracy {g['accuracy']} "
          f"vs baseline 0 ({g['correct']} right), coverage {g['coverage']}, precision when offered "
          f"{g['precision_when_offered']}, risky top-1 blocked {g['risky_top1_blocked']} -> "
          f"{'PASS' if g['pass'] else 'FAIL'}{' (FICTIONAL fixture, not a result)' if prior['sample_only'] else ''}")
    print(population.status(Path.home() / ".marble" / "personal", args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
