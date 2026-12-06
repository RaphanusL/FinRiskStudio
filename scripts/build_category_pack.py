"""Validate and compile category-specific risk knowledge cards."""
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
import yaml


PACK_DIR = Path(__file__).resolve().parents[1] / "knowledge_packs"
NAME = "category-risks-v0.1.0"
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


class CategoryCard(BaseModel):
    model_config = ConfigDict(extra="forbid")
    card_id: Annotated[str, Field(pattern=r"^CAT-[A-Z0-9]+(?:-[A-Z0-9]+)+$")]
    category: Literal["secondhand_luxury", "secondhand_machinery"]
    jurisdiction: Literal["CN", "HK", "CN-HK", "INTL", "US-OFAC"]
    normative_force: Force
    coverage_level: Literal["overlay_only"] = "overlay_only"
    evidence_basis: Basis
    title: Text
    applies_when: Text
    business_triggers: Annotated[list[Text], Field(min_length=1)]
    requires_any_trigger: Annotated[list[Text], Field(min_length=1)]
    core_rule_and_thresholds: Text
    distinguishing_boundaries: Annotated[list[Text], Field(min_length=1)]
    sources: Annotated[list[Source], Field(min_length=1)]
    experience_notes: list[ExperienceNote] = Field(default_factory=list)


class CategoryPackSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pack_version: Literal["0.1.0"]
    original_verified_date: date
    cards: Annotated[list[CategoryCard], Field(min_length=1)]


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def compile_pack(source_bytes):
    source = CategoryPackSource.model_validate(yaml.safe_load(source_bytes))
    verified = source.original_verified_date.isoformat()
    if len({card.card_id for card in source.cards}) != len(source.cards):
        raise ValueError("品类规则 ID 重复")
    items = []
    for card in source.cards:
        payload = card.model_dump(mode="json", exclude_none=True)
        payload["source_url"] = card.sources[0].url
        notes = ""
        if card.experience_notes:
            tiers = sorted({n.tier for n in card.experience_notes})
            notes = f"包含经验性实务标注（{', '.join(tiers)}），须与成文法硬性规定区分表述并待产品负责人确认。"
        items.append(
            dict(
                id=card.card_id,
                kind="card",
                source_file=NAME + ".yaml",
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
                NAME + ".yaml": sha256(source_bytes).hexdigest(),
                NAME + ".json": digest,
            },
        )
    )
    return compiled, manifest


if __name__ == "__main__":
    compiled, manifest = compile_pack((PACK_DIR / (NAME + ".yaml")).read_bytes())
    (PACK_DIR / (NAME + ".json")).write_bytes(compiled)
    (PACK_DIR / (NAME + ".manifest.json")).write_bytes(manifest)
    print(f"{NAME}: {len(json.loads(compiled)['items'])} cards; SHA-256 {sha256(compiled).hexdigest()}")
