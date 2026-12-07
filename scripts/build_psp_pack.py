"""Validate and compile the locally curated official-source PSP rule cards."""
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator
import yaml


PACK_DIR = Path(__file__).resolve().parents[1] / "knowledge_packs"
NAME = "psp-intl-v0.2.1"
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Force = Literal["binding_un_sanctions", "extraterritorial_sanctions", "domestic_hard_law",
                "intergovernmental_soft_law", "correspondent_banking_standard"]


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Text
    url: Text

    @field_validator("url")
    @classmethod
    def secure_source(cls, value):
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("官方来源须为完整 HTTPS URL")
        return value


class Card(BaseModel):
    model_config = ConfigDict(extra="forbid")
    card_id: Annotated[str, Field(pattern=r"^[A-Z0-9]+(?:-[A-Z0-9]+)+$")]
    jurisdiction: Literal["INTL", "CN", "HK", "US-OFAC", "SG", "SEA", "APG", "MENAFATF", "EU-EBA"]
    normative_force: Force
    coverage_level: Literal["statute_covered", "overlay_only"]
    title: Text
    business_triggers: Annotated[list[Text], Field(min_length=1)]
    requires_any_trigger: Annotated[list[Text], Field(min_length=1)] | None = None
    applies_when: Text | None = None
    core_rule_and_thresholds: Text
    distinguishing_boundaries: Annotated[list[Text], Field(min_length=1)]
    screening_baseline: date | None = None
    live_screening_required: bool = False
    sources: Annotated[list[Source], Field(min_length=1)]

    @model_validator(mode="after")
    def check_scope(self):
        if self.coverage_level == "statute_covered" and (
            self.jurisdiction not in {"CN", "HK", "SG"} or self.normative_force != "domestic_hard_law"
        ):
            raise ValueError("属地成文法覆盖必须由对应属地的硬法支持")
        if self.live_screening_required != (self.screening_baseline is not None):
            raise ValueError("动态名单卡必须同时标记静态基准日和实时筛查要求")
        return self


class PackSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pack_version: Literal["0.2.0", "0.2.1"]
    original_verified_date: date
    cards: Annotated[list[Card], Field(min_length=1)]


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def compile_pack(source_bytes):
    source = PackSource.model_validate(yaml.safe_load(source_bytes))
    verified = source.original_verified_date.isoformat()
    if len({card.card_id for card in source.cards}) != len(source.cards):
        raise ValueError("规则 ID 重复")
    items = []
    for card in source.cards:
        if card.screening_baseline and card.screening_baseline > source.original_verified_date:
            raise ValueError("名单基准日晚于核验日")
        payload = card.model_dump(mode="json", exclude_none=True)
        payload["source_url"] = card.sources[0].url
        notes = ""
        if card.live_screening_required:
            notes = f"静态基准 {card.screening_baseline}。实盘交易前实时核对最新官方名单、适用措施及许可。"
        items.append(dict(id=card.card_id, kind="card", source_file=NAME + ".yaml",
                          source_tier="public_core", original_verified_date=verified,
                          legal_status="in_force", transition_notes=notes, payload=payload))
    compiled = encode(dict(pack_version=source.pack_version, original_verified_date=verified, items=items))
    digest = sha256(compiled).hexdigest()
    manifest = encode(dict(pack_version=source.pack_version, original_verified_date=verified,
                           counts={"card": len(items)}, sha256=digest,
                           artifacts={NAME + ".yaml": sha256(source_bytes).hexdigest(),
                                      NAME + ".json": digest}))
    return compiled, manifest


if __name__ == "__main__":
    compiled, manifest = compile_pack((PACK_DIR / (NAME + ".yaml")).read_bytes())
    (PACK_DIR / (NAME + ".json")).write_bytes(compiled)
    (PACK_DIR / (NAME + ".manifest.json")).write_bytes(manifest)
    print(f"{NAME}: {len(json.loads(compiled)['items'])} cards; SHA-256 {sha256(compiled).hexdigest()}")
