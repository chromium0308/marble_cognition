"""Recipe: what Lychee learned from one demonstration of slack-bug-to-jira."""
from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

WORKFLOW_ID = "slack-bug-to-jira"
PROVENANCES = ("synthetic", "live")
FIELD_KEYS = ("summary", "steps", "component", "labels", "priority", "link")


_ROLLOUT_PROVENANCE = {"synthetic": "synthetic", "consented-human": "live", "live": "live"}


@dataclass
class Recipe:
    recipe_id: str
    workflow_id: str = WORKFLOW_ID
    provenance: str = "live"
    source: dict[str, Any] = field(default_factory=dict)
    fields: dict[str, Any] = field(default_factory=dict)
    ticket: str = ""
    reply: str = ""
    steps: list[dict[str, Any]] = field(default_factory=list)
    duration_ms: int = 0
    version: int = 1

    def __post_init__(self) -> None:
        if self.provenance not in PROVENANCES:
            raise ValueError(f"provenance must be one of {PROVENANCES}, got {self.provenance!r}")

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return {"version": d.pop("version"), **d}

    def to_json(self, indent: int | None = None) -> str:
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Recipe":
        if not isinstance(d, dict) or not str(d.get("recipe_id", "")).strip():
            raise ValueError("recipe needs a recipe_id")
        f = d.get("fields") or {}
        labels = f.get("labels") or []
        if isinstance(labels, str):
            labels = [s.strip().lower() for s in labels.split(",") if s.strip()]
        fields = {k: f.get(k, "") for k in FIELD_KEYS}
        fields["labels"] = list(labels)
        return cls(
            recipe_id=str(d["recipe_id"]), workflow_id=str(d.get("workflow_id", WORKFLOW_ID)),
            provenance=str(d.get("provenance", "live")), source=dict(d.get("source") or {}), fields=fields,
            ticket=str(d.get("ticket", "")), reply=str(d.get("reply", "")),
            steps=[dict(s) for s in d.get("steps") or []], duration_ms=int(d.get("duration_ms", 0)),
            version=int(d.get("version", 1)),
        )

    @classmethod
    def from_json(cls, s: str | dict[str, Any]) -> "Recipe":
        return cls.from_dict(json.loads(s) if isinstance(s, (str, bytes)) else s)

    @classmethod
    def from_rollout(cls, rollout: dict[str, Any]) -> "Recipe":
        if not isinstance(rollout, dict) or not rollout.get("rollout_id") or not rollout.get("events"):
            raise ValueError("not a rollout")
        prov = _ROLLOUT_PROVENANCE.get(rollout.get("provenance"))
        if prov is None:
            raise ValueError(f"unknown rollout provenance {rollout.get('provenance')!r}")
        result = rollout.get("result") or {}
        events = rollout["events"]
        ticket = str(result.get("ticket", ""))
        url = str(result.get("url", "")) or (f"https://northwind.jira.test/browse/{ticket}" if ticket else "")
        reply = str(result.get("reply", "")) or (f"Filed {ticket}: {url}" if ticket else "")
        steps = [
            {"app": e.get("app", ""), "type": e["type"], "target": e["target"]}
            for e in events if e.get("type") != "observe"
        ]
        first, last = events[0]["t_ms"], events[-1]["t_ms"]
        return cls.from_dict({
            "recipe_id": rollout["rollout_id"], "workflow_id": rollout.get("workflow_id", WORKFLOW_ID),
            "provenance": prov, "source": rollout.get("source") or {}, "fields": result.get("fields") or {},
            "ticket": ticket, "reply": reply, "steps": steps, "duration_ms": max(0, last - first),
        })


class RecipeStore:
    """Loads rollouts (`<id>.json`) and recipes (`<id>.recipe.json`) from directories; a recipe file wins."""

    def __init__(self, dirs: list[Path]):
        self.dirs = [Path(d) for d in dirs]

    def all(self) -> list[Recipe]:
        out: dict[str, Recipe] = {}
        saved: set[str] = set()
        for d in self.dirs:
            if not d.is_dir():
                continue
            for path in sorted(d.glob("*.json")):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    r = Recipe.from_dict(data) if "recipe_id" in data else Recipe.from_rollout(data)
                except Exception as exc:  # bad file: skip, never crash the runtime
                    log.warning("ignoring %s: %s", path, exc)
                    continue
                if path.name.endswith(".recipe.json"):  # a saved recipe wins over its rollout-derived twin
                    if r.recipe_id not in saved:
                        out[r.recipe_id] = r
                        saved.add(r.recipe_id)
                else:
                    out.setdefault(r.recipe_id, r)
        return sorted(out.values(), key=lambda r: r.recipe_id)

    def save(self, recipe: Recipe, rollout: dict[str, Any] | None, dir: Path) -> list[Path]:
        """Write the rollout (`<rollout_id>.json`, if given) and `<recipe_id>.recipe.json` into dir."""
        dir = Path(dir)
        dir.mkdir(parents=True, exist_ok=True)
        paths = []
        if rollout is not None:
            p = dir / f"{rollout['rollout_id']}.json"
            p.write_text(json.dumps(rollout, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            paths.append(p)
        p = dir / f"{recipe.recipe_id}.recipe.json"
        p.write_text(recipe.to_json(indent=2) + "\n", encoding="utf-8")
        paths.append(p)
        return paths
