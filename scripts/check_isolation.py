"""Inspect this repository only. Never resolve, open or enumerate the excluded project."""
import hashlib
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.config import DEFAULT_DATA, validate_data_dir

FORBIDDEN = "workbench" + "2.0"
# Only exact immutable planning inputs may quote the isolation policy.
PLANS = {
    "docs/history/FinRisk_Studio_总体规划与任务书.md": "d8105c660c72e8a4854f48d36550f6f9062927eee33783b6f3825e0b57f53dc5",
    "docs/history/FinRisk_Studio_总体规划与实施蓝图.md": "d78a68c550e1d3a299f23a89f39473f1de3cbcd1351f5ae9e1b0ccdcf1ac3a8c",
    "docs/history/Packet0_Codex执行任务单与盲测题库.md": "bd11303ae6c7b3d1377f15d0db471130e82e78eb9a3fd573e379bc51776c4db6",
}
GENERATED = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", "dist"}


def scan(root):
    failures = []
    for folder, dirs, names in os.walk(root, followlinks=False):
        here = Path(folder)
        for name in list(dirs):
            path = here / name
            if path.is_symlink() or path.is_junction():
                failures.append(str(path.relative_to(root)))
                dirs.remove(name)
            elif name in GENERATED:
                dirs.remove(name)
        for name in names:
            path = here / name
            rel = path.relative_to(root).as_posix()
            if path.is_symlink() or path.is_junction() or FORBIDDEN in rel.casefold():
                failures.append(rel)
                continue
            data = path.read_bytes()
            if PLANS.get(rel) == hashlib.sha256(data).hexdigest():
                continue
            if FORBIDDEN.encode() in data.lower() or FORBIDDEN.encode("utf-16-le") in data.lower():
                failures.append(rel)
    return failures


if __name__ == "__main__":
    try:
        directory = validate_data_dir(os.environ.get("FINRISK_DATA_DIR", DEFAULT_DATA))
        bad = scan(ROOT)
        if bad:
            raise ValueError("项目引用或链接越界：" + ", ".join(bad))
        print(f"PASS repository isolation | repository: {ROOT} | private data: {directory}")
    except ValueError as exc:
        sys.exit(str(exc))
