"""Validate and compile category-specific risk knowledge cards."""
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator
import yaml


PACK_DIR = Path(__file__).resolve().parents[1] / "knowledge_packs"
NAME = "category-risks-v0.1.2"
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Force = Literal[
    "domestic_hard_law",
    "extraterritorial_sanctions",
    "intergovernmental_soft_law",
    "correspondent_banking_standard",
]
Basis = Literal[
    "official_verified",
    "mixed_with_experience",
    "historical_experience",
    "org_house_view",
]


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Text
    url: Text
    verified_date: date

    @field_validator("url")
    @classmethod
    def secure_source(cls, value):
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("来源须为完整 HTTPS URL")
        return value


class ExperienceNote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tier: Literal["historical_experience", "org_house_view"]
    statement: Text
    needs_owner_confirmation: bool = True
    confirmed_by: Text | None = None
    confirmed_date: date | None = None

    @model_validator(mode="after")
    def check_confirmation(self):
        if not self.needs_owner_confirmation and (not self.confirmed_by or not self.confirmed_date):
            raise ValueError("已确认的经验口径必须写明确认人与确认日期")
        return self


class CategoryCard(BaseModel):
    model_config = ConfigDict(extra="forbid")
    card_id: Annotated[str, Field(pattern=r"^(?:CAT|HOUSE)-[A-Z0-9]+(?:-[A-Z0-9]+)+$")]
    category: Literal["secondhand_luxury", "secondhand_machinery", "fund_chain_structure"]
    jurisdiction: Literal["CN", "HK", "CN-HK", "INTL", "US-OFAC"]
    normative_force: Force
    coverage_level: Literal["overlay_only"] = "overlay_only"
    evidence_basis: Basis
    title: Text
    applies_when: Text
    business_triggers: Annotated[list[Text], Field(min_length=1)]
    requires_any_trigger: Annotated[list[Text], Field(min_length=1)]
    material_triggers: Annotated[list[Text], Field(min_length=1)] | None = None
    core_rule_and_thresholds: Text
    distinguishing_boundaries: Annotated[list[Text], Field(min_length=1)]
    sources: Annotated[list[Source], Field(min_length=1)]
    experience_notes: list[ExperienceNote] = Field(default_factory=list)


class CategoryPackSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pack_version: Literal["0.1.0", "0.1.1", "0.1.2"]
    original_verified_date: date
    cards: Annotated[list[CategoryCard], Field(min_length=1)]


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def compile_pack(source_bytes):
    source = CategoryPackSource.model_validate(yaml.safe_load(source_bytes))
    name = "category-risks-v" + source.pack_version
    verified = source.original_verified_date.isoformat()
    if len({card.card_id for card in source.cards}) != len(source.cards):
        raise ValueError("品类规则 ID 重复")
    items = []
    for card in source.cards:
        payload = card.model_dump(mode="json", exclude_none=True)
        payload["source_url"] = card.sources[0].url
        notes = ""
        if card.experience_notes:
            confirmed = [n for n in card.experience_notes if not n.needs_owner_confirmation]
            pending = [n for n in card.experience_notes if n.needs_owner_confirmation]
            parts = []
            if confirmed:
                tiers = " / ".join(sorted({n.tier for n in confirmed}))
                label = "经验或机构口径" if "historical_experience" in tiers else "机构口径"
                dates = sorted({f"{n.confirmed_by} {n.confirmed_date} 确认" for n in confirmed})
                parts.append(f"含已确认{label}（{tiers}，{'、'.join(dates)}）")
            if pending:
                tiers = sorted({n.tier for n in pending})
                parts.append(f"含待确认经验标注（{', '.join(tiers)}）")
            notes = "；".join(parts) + "，须与成文法硬性规定区分表述。"
        items.append(
            dict(
                id=card.card_id,
                kind="card",
                source_file=name + ".yaml",
                source_tier="public_core",
                original_verified_date=verified,
                legal_status="in_force",
                transition_notes=notes,
                payload=payload,
            )
        )
    compiled = encode(
        dict(pack_version=source.pack_version, original_verified_date=verified, items=items)
    )
    digest = sha256(compiled).hexdigest()
    manifest = encode(
        dict(
            pack_version=source.pack_version,
            original_verified_date=verified,
            counts={"card": len(items)},
            sha256=digest,
            artifacts={
                name + ".yaml": sha256(source_bytes).hexdigest(),
                name + ".json": digest,
            },
        )
    )
    return compiled, manifest


if __name__ == "__main__":
    compiled, manifest = compile_pack((PACK_DIR / (NAME + ".yaml")).read_bytes())
    (PACK_DIR / (NAME + ".json")).write_bytes(compiled)
    (PACK_DIR / (NAME + ".manifest.json")).write_bytes(manifest)
    print(f"{NAME}: {len(json.loads(compiled)['items'])} cards; SHA-256 {sha256(compiled).hexdigest()}")
