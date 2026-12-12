"""Run Marble's upstream validator against Lychee workflow folders without touching upstream."""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
UPSTREAM_VALIDATE = REPO / "upstream" / "make-it-hackathon" / "scripts" / "validate.py"
LYCHEE_DATA = REPO / "data" / "lychee"


def validate_tree(data_dir: Path | str = LYCHEE_DATA) -> str:
    """Validate `data_dir` (a workflow folder holding workflow.json, or a folder of such folders).

    Copies upstream validate.py to <tmp>/scripts/ and the workflow folder(s) to <tmp>/data/, runs it and
    returns stdout. Raises RuntimeError with the validator's output on failure.
    """
    data_dir = Path(data_dir)
    folders = [data_dir] if (data_dir / "workflow.json").is_file() else sorted(
        p.parent for p in data_dir.glob("*/workflow.json"))
    if not folders:
        raise RuntimeError(f"no workflow.json under {data_dir}")
    with tempfile.TemporaryDirectory(prefix="lychee-validate-") as tmp:
        tmp_path = Path(tmp)
        (tmp_path / "scripts").mkdir()
        shutil.copy(UPSTREAM_VALIDATE, tmp_path / "scripts" / "validate.py")
        for f in folders:
            shutil.copytree(f, tmp_path / "data" / f.name)
        proc = subprocess.run([sys.executable, str(tmp_path / "scripts" / "validate.py")],
                              capture_output=True, text=True, cwd=tmp)
    if proc.returncode != 0:
        raise RuntimeError(f"validate.py failed ({proc.returncode}):\n{proc.stdout}\n{proc.stderr}")
    return proc.stdout
