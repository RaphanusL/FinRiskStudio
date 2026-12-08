"""Rebuild from immutable Git objects. The Skill working tree is never read by the compiler."""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess

from jsonschema import Draft202012Validator, FormatChecker
import yaml

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(
    os.environ.get("FINRISK_SKILL_SOURCE")
    or (ROOT.parent / "crossborder-pay-legal-skills")
)
TAG = "v2.2.0"
COMMIT = "af19c79efb740bc458227ae44593a37dbb721b7f"
AUDIT = "06b6e4ee2011ec54d18b9b4428a25c1ec6869698"
PREFIX = "skills/crossborder-pay-legal/"
BASELINE = "2026-11-30"
PATCHES = {
    "HK-DPMS-2025-001": "第615章第5B部改为第5C部",
    "HK-F1-MLO-PREFUNDING-BOUNDARY": "Cap. 163 改为具体官方页面，清除未获支持的 2020-01-01 生效日",
    "HK-F3-TID-STRATEGIC-CONTROL": "清除未获支持的 Cap. 60G 2021-01-01 生效日",
    "HK-F4-AMLO-CDD-THRESHOLDS-AND-EDD": "香港海关 AMLO 指引由首页改为官方 PDF",
}
MLO, TID, CDD = list(PATCHES)[1:]
DRAFT = "CN-DRAFT-SAFE-2026-PSP-SCOPE"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def compile_pack(repo, out):
    if Path(repo).absolute() != SOURCE.absolute() or Path(out).absolute() != (ROOT / "knowledge_packs").absolute():
        raise ValueError("编译器只接受约定的来源与本项目知识包目录")
    def git(*args):
        return subprocess.check_output(["git", "--no-optional-locks", "-C", str(repo), *args])

    if git("rev-parse", TAG + "^{commit}").decode().strip() != COMMIT:
        raise ValueError("v2.2.0 标签与锁定提交不符")
    read = lambda rev, path: git("show", f"{rev}:{path}")
    paths = git("ls-tree", "-r", "--name-only", COMMIT, "--", PREFIX).decode().splitlines()
    runtime = {p.removeprefix(PREFIX): read(COMMIT, p) for p in paths}
    fact_files = sorted(p for p in runtime if p.startswith("facts/") and p.endswith(".yaml"))
    if len(fact_files) != 7 or len(runtime) != 12:
        raise ValueError("源文件数量变化")
    schema = yaml.safe_load(read(COMMIT, "schemas/fact_card.schema.yaml"))
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    hard = read(AUDIT, PREFIX + "references/cn-hk-hard-facts.md").decode()
    precedents = read(AUDIT, PREFIX + "references/precedents.md").decode()
    mlo_url = "https://www.elegislation.gov.hk/hk/cap163"
    cdd_url = "https://eservices.customs.gov.hk/MSOS/download/guideline/AMLO_Guideline_zh_TW.pdf"
    for needle in (mlo_url, cdd_url, "Cap. 60G", "2026-12-01", "仍处公开征求意见阶段"):
        if needle not in hard:
            raise ValueError("审计出处不匹配：" + needle)
    if "5C" not in precedents:
        raise ValueError("未找到判例修订依据")
    items = []
    counts = {"card": 0, "case": 0}
    seen = set()
    for name in fact_files:
        original = yaml.safe_load(runtime[name])
        validator.validate(original)
        date = original["metadata"]["last_verified_date"]
        if date != BASELINE:
            raise ValueError("原始核验基准日不一致")
        for kind in counts:
            for raw in original.get(kind + "s", []):
                row = copy.deepcopy(raw)
                id_ = row[kind + "_id"]
                if id_ in seen:
                    raise ValueError("重复知识 ID：" + id_)
                seen.add(id_)
                notes = ""
                if id_ == "HK-DPMS-2025-001":
                    old, = row["matched_provisions"]
                    if "第5B部" not in old:
                        raise ValueError("判例补丁前置条件不符")
                    row["matched_provisions"] = [old.replace("第5B部", "第5C部")]
                if id_ in (MLO, TID):
                    expected = "2020-01-01" if id_ == MLO else "2021-01-01"
                    if row["effective_date"] != expected:
                        raise ValueError("生效日补丁前置条件不符")
                    row["effective_date"] = None
                    notes = "截至原始核验日按现行口径收录；具体历史版本须另核。"
                if id_ in (MLO, CDD):
                    row.update(source_url=mlo_url if id_ == MLO else cdd_url, url_specificity="exact_page")
                if id_ == DRAFT:
                    notes = "归档复核日 2026-12-01：反馈期届满时仍为征求意见稿，后续状态待核。"
                # Validate corrected payloads with the tag schema. Its old non-null date rule
                # cannot express the two audited unknown dates. Only that assertion is relaxed.
                checked = {**original, kind + "s": [row]}
                errors = list(validator.iter_errors(checked))
                for e in errors:
                    if not (id_ in (MLO, TID) and e.validator == "type"
                            and list(e.path) == ["cards", 0, "effective_date"] and e.instance is None):
                        raise e
                items.append(dict(id=id_, kind=kind, source_file=name, source_tier="public_core",
                                  original_verified_date=date, legal_status=row["regime_status"],
                                  transition_notes=notes, payload=row))
                counts[kind] += 1
    required_ids = set(PATCHES) | {DRAFT}
    if counts != {"card": 36, "case": 12} or not required_ids.issubset(seen):
        raise ValueError("知识记录或补丁缺失")
    data = encode({"pack_version": "0.1.0", "original_verified_date": BASELINE, "items": items})
    artifacts = {"cn-hk-v0.1.0.json": data, "skill-baseline.md": runtime["SKILL.md"]}
    artifacts.update({TAG + "/" + p: b for p, b in runtime.items() if p != "SKILL.md"})
    manifest = dict(tag=TAG, source_commit=COMMIT, audit_commit=AUDIT,
                    original_verified_date=BASELINE, counts=counts, patches=PATCHES,
                    review_note={"id": DRAFT, "date": "2026-12-01"}, sha256=digest(data),
                    source_blobs={name: digest(b) for name, b in runtime.items()},
                    artifacts={p: digest(b) for p, b in artifacts.items()})
    artifacts["manifest.json"] = encode(manifest)
    for name, content in artifacts.items():
        dest = out / name
        if dest.resolve() != dest or any(p.is_symlink() or p.is_junction() for p in (dest, *dest.parents)):
            raise ValueError("知识包目标不可经过链接或目录联接")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists() or dest.read_bytes() != content:
            dest.write_bytes(content)
    print(f"PASS {TAG}@{COMMIT[:7]} | 7 YAML | 36 cards + 12 cases | four patches + draft review")
    print("SHA-256", manifest["sha256"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    args = parser.parse_args()
    compile_pack(args.source, ROOT / "knowledge_packs")
