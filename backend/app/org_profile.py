"""Two-layer organization profile management, draft presets, diff preview, and immutable snapshots."""

from datetime import date, datetime, timezone
import hashlib
import json
import re
from typing import Literal, Self
from uuid import uuid4

from fastapi import HTTPException
from pydantic import Field, field_validator, model_validator

from .db import atomic, normalize_capabilities
from .egress import EgressGate
from .llm_client import unframe
from .progressive import Transport
from .proposals import Closed, DateText, Text

CONTROL_CAPABILITY_KEYS = (
    "sanctions_screening",
    "shipping_doc_screening",
    "cross_merchant_linkage",
    "post_tx_category_drift",
    "str_reporting",
)

ControlCapabilityStatus = Literal[
    "live_unverified",
    "manual_review",
    "not_equipped",
]

DEFAULT_CONTROL_CAPABILITIES: dict[str, str] = {
    key: "live_unverified" for key in CONTROL_CAPABILITY_KEYS
}

CAPABILITY_LABELS = {
    "sanctions_screening": "制裁与名单筛查",
    "shipping_doc_screening": "航运与物流单证筛查",
    "cross_merchant_linkage": "跨商户关联穿透",
    "post_tx_category_drift": "交易后品类漂移监测",
    "str_reporting": "大额与可疑报告能力",
}

CAPABILITY_STATUS_LABELS = {
    "live_unverified": "已上线待验证",
    "manual_review": "人工审核",
    "not_equipped": "尚未具备",
}

ENTITY_ROLE_LABELS = {
    "licensed_operating": "持牌展业主体",
    "group_tech_ops": "集团技术与运营支持主体",
    "holding_company": "控股或持股主体",
    "external_affiliate_ref": "外部关联业务方",
}

CHANNEL_STATUS_LABELS = {
    "primary_active": "主用通道",
    "verified_standby": "已验证备用通道",
    "signed_unverified": "已签约待验证",
}

FIELD_LABELS = {
    "unlicensed_elsewhere_declared": "未登记法域按未持牌处理",
    "name": "名称",
    "entity_kind": "主体类别",
    "jurisdiction": "注册法域",
    "entity_role": "主体角色定位",
    "parent_entity_id": "上级关联主体",
    "control_relation": "股权与控制关系",
    "ownership_origin": "最终控股背景属地",
    "extraterritorial_flags": "特殊域外管辖连接点",
    "ops_substance_status": "本地运营实质状态",
    "outsourcing_sla_status": "集团外包服务协议状态",
    "pcg_status": "母公司担保或授信连带状态",
    "is_active": "启用状态",
    "license_kind": "牌照类别",
    "scope_desc": "许可业务范围",
    "valid_from": "生效日期",
    "valid_to": "到期日期",
    "renewal_due_date": "证照续期日",
    "volume_cap_note": "核定限额或升级阈值",
    "account_kind": "账户类别",
    "legal_holder_entity_id": "法定开户主体",
    "instruction_controller_entity_id": "划付指令控制主体",
    "issuer_entity_id": "开户机构主体",
    "upstream_correspondent_entity_id": "上游清算主体",
    "legal_ownership_status": "客户资金法律权属隔离",
    "setoff_waived_status": "银行放弃抵销权状态",
    "channel_status": "通道主备状态",
    "correspondent_bank": "底层清算行",
    "clearing_network": "清算网络",
    "local_licensed_partner": "底层当地持牌合作机构",
    "negative_redlines": "上游通道禁入清单",
    "review_due_date": "协议年审日",
}

_UNKNOWN_MARKERS = frozenset({"", "unknown", "待核", "待核实", "未知", "n/a", "tbd"})


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _norm_dep(value: str | None) -> str:
    if not value:
        return ""
    cleaned = value.strip()
    if cleaned.casefold() in _UNKNOWN_MARKERS:
        return ""
    return cleaned


def _parse_json_list(raw) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    if isinstance(raw, str) and raw.strip():
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, list):
                return [str(x).strip() for x in loaded if str(x).strip()]
        except ValueError:
            pass
    return []


class ProfileEntityInput(Closed):
    id: Text | None = None
    ref: Text | None = None
    name: Text
    entity_kind: Text = "unknown"
    jurisdiction: Text | None = None
    entity_role: Literal[
        "licensed_operating", "group_tech_ops", "holding_company", "external_affiliate_ref"
    ] = "licensed_operating"
    parent_entity_id: Text | None = None
    control_relation: Literal[
        "independent",
        "holding_parent",
        "intermediate_holding",
        "controlled_subsidiary",
        "common_control",
        "external_related",
    ] = "independent"
    ownership_origin: Text | None = None
    extraterritorial_flags: list[Text] = Field(default_factory=list)
    ops_substance_status: Literal["local_substantive", "cross_border_outsourced", "unknown"] = "unknown"
    outsourcing_sla_status: Literal["verified", "missing", "unknown", "not_applicable"] = "unknown"
    pcg_status: Literal["no_parent_guarantee", "parent_guarantee_or_credit", "unknown"] = "unknown"
    is_active: bool = True


class ProfileLicenseInput(Closed):
    id: Text | None = None
    ref: Text | None = None
    entity_id: Text
    license_kind: Text
    scope_desc: Text | None = None
    valid_from: DateText | None = None
    valid_to: DateText | None = None
    renewal_due_date: DateText | None = None
    volume_cap_note: Text | None = None
    is_active: bool = True

    @model_validator(mode="after")
    def check_term(self) -> Self:
        if self.valid_from and self.valid_to and date.fromisoformat(self.valid_from) > date.fromisoformat(self.valid_to):
            raise ValueError("牌照到期日不得早于生效日")
        return self


class ProfileAccountInput(Closed):
    id: Text | None = None
    ref: Text | None = None
    name: Text
    account_kind: Text = "unknown"
    issuer_entity_id: Text | None = None
    legal_holder_entity_id: Text | None = None
    instruction_controller_entity_id: Text | None = None
    upstream_correspondent_entity_id: Text | None = None
    legal_ownership_status: Text = "unknown"
    setoff_waived_status: Text = "unknown"
    channel_status: Literal["primary_active", "verified_standby", "signed_unverified"] = "primary_active"
    correspondent_bank: Text | None = None
    clearing_network: Text | None = None
    local_licensed_partner: Text | None = None
    negative_redlines: list[Text] = Field(default_factory=list)
    review_due_date: DateText | None = None
    is_active: bool = True


class ProfileDraftPayload(Closed):
    mode: Literal["full", "patch"] = "full"
    unlicensed_elsewhere_declared: bool | None = None
    entities: list[ProfileEntityInput] = Field(default_factory=list)
    licenses: list[ProfileLicenseInput] = Field(default_factory=list)
    accounts: list[ProfileAccountInput] = Field(default_factory=list)


class ProfileCommitInput(ProfileDraftPayload):
    change_basis: str
    effective_date: DateText | None = None
    create_review_actions: bool = False
    source_proposal_id: Text | None = None

    @field_validator("change_basis")
    @classmethod
    def require_basis(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("变更依据不能为空")
        return cleaned


class RiskControlsInput(Closed):
    control_capabilities: dict[str, ControlCapabilityStatus]
    allow_prefunding: Literal["allowed", "prohibited", "unknown"] = "unknown"
    max_float_days_limit: int | None = Field(default=None, ge=0)
    daily_ledger_reconciliation: Literal["verified", "unverified", "unknown"] = "unknown"
    escalation_threshold_note: str | None = None
    standard_contract_role: Literal["pure_clearing_agent", "payee_agent", "unknown"] = "unknown"

    @field_validator("control_capabilities")
    @classmethod
    def check_capability_keys(cls, value: dict[str, ControlCapabilityStatus]) -> dict[str, ControlCapabilityStatus]:
        unknown_keys = set(value) - set(CONTROL_CAPABILITY_KEYS)
        if unknown_keys:
            raise ValueError("包含未定义的风控控制能力项")
        merged = dict(DEFAULT_CONTROL_CAPABILITIES)
        merged.update(value)
        return merged


class ParseDraftInput(Closed):
    text: Text
    provenance: Literal["local_only", "manually_redacted", "synthetic"] = "manually_redacted"
    use_model: bool = True


def get_onboarding_presets() -> list[dict]:
    """Return pure frontend form draft presets with neutral designations and unknown deep-water fields."""
    return [
        {
            "preset_id": "hk_mso",
            "title": "单一香港 MSO 支付机构草稿",
            "description": "适用于以香港持牌子公司为核心展业主体的单牌照跨境支付机构，深水区条款默认待核实。",
            "draft": {
                "mode": "full",
                "unlicensed_elsewhere_declared": True,
                "entities": [
                    {
                        "ref": "@ent_hk",
                        "name": "香港持牌子公司",
                        "entity_kind": "licensed_psp",
                        "jurisdiction": "HK",
                        "entity_role": "licensed_operating",
                        "parent_entity_id": None,
                        "control_relation": "independent",
                        "ownership_origin": "unknown",
                        "extraterritorial_flags": [],
                        "ops_substance_status": "unknown",
                        "outsourcing_sla_status": "unknown",
                        "pcg_status": "unknown",
                        "is_active": True,
                    }
                ],
                "licenses": [
                    {
                        "ref": "@lic_hk",
                        "entity_id": "@ent_hk",
                        "license_kind": "HK_MSO",
                        "scope_desc": "货币兑换及跨境汇款服务",
                        "valid_from": None,
                        "valid_to": None,
                        "renewal_due_date": None,
                        "volume_cap_note": None,
                        "is_active": True,
                    }
                ],
                "accounts": [
                    {
                        "ref": "@acc_hk",
                        "name": "合作银行 A 香港结算账户",
                        "account_kind": "bank_settlement",
                        "legal_holder_entity_id": "@ent_hk",
                        "instruction_controller_entity_id": "@ent_hk",
                        "legal_ownership_status": "unknown",
                        "setoff_waived_status": "unknown",
                        "channel_status": "primary_active",
                        "correspondent_bank": "unknown",
                        "clearing_network": None,
                        "local_licensed_partner": None,
                        "negative_redlines": [],
                        "review_due_date": None,
                        "is_active": True,
                    }
                ],
            },
        },
        {
            "preset_id": "hk_sg_hub",
            "title": "港新双持牌支付机构草稿",
            "description": "适用于同时持有香港 MSO 与新加坡 MPI 牌照的双枢纽支付集团，主体与通道按法人分列。",
            "draft": {
                "mode": "full",
                "unlicensed_elsewhere_declared": True,
                "entities": [
                    {
                        "ref": "@ent_hk",
                        "name": "机构甲（香港持牌子公司）",
                        "entity_kind": "licensed_psp",
                        "jurisdiction": "HK",
                        "entity_role": "licensed_operating",
                        "parent_entity_id": None,
                        "control_relation": "common_control",
                        "ownership_origin": "unknown",
                        "extraterritorial_flags": [],
                        "ops_substance_status": "unknown",
                        "outsourcing_sla_status": "unknown",
                        "pcg_status": "unknown",
                        "is_active": True,
                    },
                    {
                        "ref": "@ent_sg",
                        "name": "机构乙（新加坡持牌子公司）",
                        "entity_kind": "licensed_psp",
                        "jurisdiction": "SG",
                        "entity_role": "licensed_operating",
                        "parent_entity_id": None,
                        "control_relation": "common_control",
                        "ownership_origin": "unknown",
                        "extraterritorial_flags": [],
                        "ops_substance_status": "unknown",
                        "outsourcing_sla_status": "unknown",
                        "pcg_status": "unknown",
                        "is_active": True,
                    },
                ],
                "licenses": [
                    {
                        "ref": "@lic_hk",
                        "entity_id": "@ent_hk",
                        "license_kind": "HK_MSO",
                        "scope_desc": "货币兑换及跨境汇款服务",
                        "valid_from": None,
                        "valid_to": None,
                        "renewal_due_date": None,
                        "volume_cap_note": None,
                        "is_active": True,
                    },
                    {
                        "ref": "@lic_sg",
                        "entity_id": "@ent_sg",
                        "license_kind": "SG_MPI",
                        "scope_desc": "跨境汇款及受规管支付服务",
                        "valid_from": None,
                        "valid_to": None,
                        "renewal_due_date": None,
                        "volume_cap_note": None,
                        "is_active": True,
                    },
                ],
                "accounts": [
                    {
                        "ref": "@acc_hk",
                        "name": "合作银行 A 香港结算账户",
                        "account_kind": "bank_settlement",
                        "legal_holder_entity_id": "@ent_hk",
                        "instruction_controller_entity_id": "@ent_hk",
                        "legal_ownership_status": "unknown",
                        "setoff_waived_status": "unknown",
                        "channel_status": "primary_active",
                        "correspondent_bank": "unknown",
                        "clearing_network": None,
                        "local_licensed_partner": None,
                        "negative_redlines": [],
                        "review_due_date": None,
                        "is_active": True,
                    },
                    {
                        "ref": "@acc_sg",
                        "name": "合作银行 B 新加坡结算账户",
                        "account_kind": "bank_settlement",
                        "legal_holder_entity_id": "@ent_sg",
                        "instruction_controller_entity_id": "@ent_sg",
                        "legal_ownership_status": "unknown",
                        "setoff_waived_status": "unknown",
                        "channel_status": "primary_active",
                        "correspondent_bank": "unknown",
                        "clearing_network": None,
                        "local_licensed_partner": None,
                        "negative_redlines": [],
                        "review_due_date": None,
                        "is_active": True,
                    },
                ],
            },
        },
        {
            "preset_id": "cn_hk_dual_hub",
            "title": "境内外双持牌支付集团草稿",
            "description": "适用于境内持牌支付子公司、香港持牌子公司及境内技术支持子公司协同的集团架构。",
            "draft": {
                "mode": "full",
                "unlicensed_elsewhere_declared": True,
                "entities": [
                    {
                        "ref": "@ent_hold",
                        "name": "集团控股主体",
                        "entity_kind": "holding_entity",
                        "jurisdiction": "CN",
                        "entity_role": "holding_company",
                        "parent_entity_id": None,
                        "control_relation": "holding_parent",
                        "ownership_origin": "unknown",
                        "extraterritorial_flags": [],
                        "ops_substance_status": "unknown",
                        "outsourcing_sla_status": "not_applicable",
                        "pcg_status": "unknown",
                        "is_active": True,
                    },
                    {
                        "ref": "@ent_cn",
                        "name": "境内持牌支付子公司",
                        "entity_kind": "licensed_psp",
                        "jurisdiction": "CN",
                        "entity_role": "licensed_operating",
                        "parent_entity_id": "@ent_hold",
                        "control_relation": "controlled_subsidiary",
                        "ownership_origin": "unknown",
                        "extraterritorial_flags": [],
                        "ops_substance_status": "unknown",
                        "outsourcing_sla_status": "unknown",
                        "pcg_status": "unknown",
                        "is_active": True,
                    },
                    {
                        "ref": "@ent_hk",
                        "name": "香港持牌子公司",
                        "entity_kind": "licensed_psp",
                        "jurisdiction": "HK",
                        "entity_role": "licensed_operating",
                        "parent_entity_id": "@ent_hold",
                        "control_relation": "controlled_subsidiary",
                        "ownership_origin": "unknown",
                        "extraterritorial_flags": [],
                        "ops_substance_status": "unknown",
                        "outsourcing_sla_status": "unknown",
                        "pcg_status": "unknown",
                        "is_active": True,
                    },
                    {
                        "ref": "@ent_tech",
                        "name": "境内技术支持子公司",
                        "entity_kind": "tech_support_entity",
                        "jurisdiction": "CN",
                        "entity_role": "group_tech_ops",
                        "parent_entity_id": "@ent_hold",
                        "control_relation": "controlled_subsidiary",
                        "ownership_origin": "unknown",
                        "extraterritorial_flags": [],
                        "ops_substance_status": "cross_border_outsourced",
                        "outsourcing_sla_status": "unknown",
                        "pcg_status": "unknown",
                        "is_active": True,
                    },
                ],
                "licenses": [
                    {
                        "ref": "@lic_cn",
                        "entity_id": "@ent_cn",
                        "license_kind": "CN_PSP",
                        "scope_desc": "支付交易处理Ⅰ类；外汇名录登记：已登记（货物贸易-跨境电商、服务贸易）；跨境人民币备案：待核实",
                        "valid_from": None,
                        "valid_to": None,
                        "renewal_due_date": None,
                        "volume_cap_note": "外汇名录单笔上限等值 5 万美元（与合作银行核定限额取孰低）",
                        "is_active": True,
                    },
                    {
                        "ref": "@lic_hk",
                        "entity_id": "@ent_hk",
                        "license_kind": "HK_MSO",
                        "scope_desc": "货币兑换及跨境汇款服务",
                        "valid_from": None,
                        "valid_to": None,
                        "renewal_due_date": None,
                        "volume_cap_note": None,
                        "is_active": True,
                    },
                ],
                "accounts": [
                    {
                        "ref": "@acc_cn",
                        "name": "合作银行 A 境内跨境结算账户",
                        "account_kind": "bank_settlement",
                        "legal_holder_entity_id": "@ent_cn",
                        "instruction_controller_entity_id": "@ent_cn",
                        "legal_ownership_status": "unknown",
                        "setoff_waived_status": "unknown",
                        "channel_status": "primary_active",
                        "correspondent_bank": "unknown",
                        "clearing_network": None,
                        "local_licensed_partner": None,
                        "negative_redlines": [],
                        "review_due_date": None,
                        "is_active": True,
                    },
                    {
                        "ref": "@acc_hk",
                        "name": "合作银行 B 香港结算账户",
                        "account_kind": "bank_settlement",
                        "legal_holder_entity_id": "@ent_hk",
                        "instruction_controller_entity_id": "@ent_hk",
                        "legal_ownership_status": "unknown",
                        "setoff_waived_status": "unknown",
                        "channel_status": "primary_active",
                        "correspondent_bank": "unknown",
                        "clearing_network": None,
                        "local_licensed_partner": None,
                        "negative_redlines": [],
                        "review_due_date": None,
                        "is_active": True,
                    },
                ],
            },
        },
        {
            "preset_id": "blank",
            "title": "空白草稿",
            "description": "从零手动录入本机构法人、牌照资质与合作银行通道。",
            "draft": {
                "mode": "full",
                "unlicensed_elsewhere_declared": True,
                "entities": [],
                "licenses": [],
                "accounts": [],
            },
        },
    ]


def _deterministic_parse_draft(raw_text: str) -> dict:
    """Parse pasted text into a structured 3-step profile draft without touching the database."""
    raw = raw_text.strip()
    entities: list[dict] = []
    licenses: list[dict] = []
    accounts: list[dict] = []
    entity_refs: dict[str, str] = {}

    def add_entity(key: str, name: str, entity_kind: str, jurisdiction: str | None, entity_role: str = "licensed_operating") -> str:
        if key in entity_refs:
            return entity_refs[key]
        ref = f"@ent_{len(entities) + 1}"
        entities.append({
            "ref": ref,
            "name": name,
            "entity_kind": entity_kind,
            "jurisdiction": jurisdiction,
            "entity_role": entity_role,
            "parent_entity_id": None,
            "control_relation": "independent",
            "ownership_origin": "unknown",
            "extraterritorial_flags": [],
            "ops_substance_status": "unknown",
            "outsourcing_sla_status": "unknown",
            "pcg_status": "unknown",
            "is_active": True,
        })
        entity_refs[key] = ref
        return ref

    if re.search(r"香港\s*MSO|HK[\s_-]*MSO|\bMSO\b", raw, re.I):
        ref = add_entity("HK", "香港持牌子公司", "licensed_psp", "HK", "licensed_operating")
        licenses.append({
            "ref": f"@lic_{len(licenses) + 1}",
            "entity_id": ref,
            "license_kind": "HK_MSO",
            "scope_desc": "货币兑换及跨境汇款服务",
            "valid_from": None,
            "valid_to": None,
            "renewal_due_date": None,
            "volume_cap_note": None,
            "is_active": True,
        })
    if re.search(r"新加坡\s*(?:MPI|SPI)|SG[\s_-]*(?:MPI|SPI)|\b(?:MPI|SPI)\b", raw, re.I):
        kind = "SG_SPI" if re.search(r"\bSPI\b", raw, re.I) and not re.search(r"\bMPI\b", raw, re.I) else "SG_MPI"
        ref = add_entity("SG", "新加坡持牌子公司", "licensed_psp", "SG", "licensed_operating")
        licenses.append({
            "ref": f"@lic_{len(licenses) + 1}",
            "entity_id": ref,
            "license_kind": kind,
            "scope_desc": "跨境汇款及受规管支付服务",
            "valid_from": None,
            "valid_to": None,
            "renewal_due_date": None,
            "volume_cap_note": None,
            "is_active": True,
        })
    if re.search(r"境内支付牌照|非银行支付机构|支付业务许可证|外汇业务名录|境内持牌支付", raw):
        ref = add_entity("CN_PSP", "境内持牌支付子公司", "licensed_psp", "CN", "licensed_operating")
        has_fx = bool(re.search(r"外汇(?:业务)?名录|跨境外汇", raw))
        has_rmb = bool(re.search(r"跨境人民币|139号", raw))
        fx_part = "已登记（具体核准子项待核对）" if has_fx else "待核实"
        rmb_part = "已通过合作银行备案" if has_rmb else "待核实"
        licenses.append({
            "ref": f"@lic_{len(licenses) + 1}",
            "entity_id": ref,
            "license_kind": "CN_PSP",
            "scope_desc": f"支付交易处理Ⅰ类；外汇名录登记：{fx_part}；跨境人民币备案：{rmb_part}",
            "valid_from": None,
            "valid_to": None,
            "renewal_due_date": None,
            "volume_cap_note": "外汇名录单笔上限等值 5 万美元（与合作银行核定限额取孰低）" if has_fx else None,
            "is_active": True,
        })
    if re.search(r"技术支持|研发外包|运营支持|境内技术|集团技术", raw):
        add_entity("TECH", "境内技术支持子公司", "tech_support_entity", "CN", "group_tech_ops")
    if re.search(r"外部关联|关联贸易平台|关联电商|导流平台", raw):
        add_entity("AFFILIATE", "外部关联贸易平台", "external_affiliate", None, "external_affiliate_ref")

    if not entities:
        jur = (
            "HK" if "香港" in raw
            else "SG" if "新加坡" in raw
            else "CN" if re.search(r"境内|中国大陆|内地", raw)
            else None
        )
        add_entity("DEFAULT", "机构甲运营主体", "operating_entity", jur, "licensed_operating")

    primary_ent = next(
        (e["ref"] for e in entities if e["entity_role"] == "licensed_operating"),
        entities[0]["ref"],
    )

    bank_matches = re.findall(
        r"(?:合作银行\s*[A-Za-z0-9甲乙丙丁]?|[A-Za-z\u4e00-\u9fff]{2,8}银行)",
        raw,
    )
    cleaned_banks: list[str] = []
    for bank in bank_matches:
        cleaned = re.sub(r"^(?:在|于|通过|开立|开有|合作|拥有|香港的|新加坡的)", "", bank).strip()
        if cleaned and cleaned not in cleaned_banks and len(cleaned) >= 3:
            cleaned_banks.append(cleaned)
    if not cleaned_banks and re.search(r"对公账户|银行账户|隔离专户|结算账户|虚拟户|\bVA\b", raw, re.I):
        cleaned_banks.append("合作银行 A")

    acc_kind = "va_segregated" if re.search(r"隔离|托管|\bVA\b|虚拟户", raw, re.I) else "bank_settlement"
    for idx, bank_name in enumerate(cleaned_banks[:3], 1):
        accounts.append({
            "ref": f"@acc_{idx}",
            "name": f"{bank_name}结算账户",
            "account_kind": acc_kind,
            "legal_holder_entity_id": primary_ent,
            "instruction_controller_entity_id": primary_ent,
            "legal_ownership_status": "unknown",
            "setoff_waived_status": "unknown",
            "channel_status": "verified_standby" if "备用" in raw else "primary_active",
            "correspondent_bank": "unknown",
            "clearing_network": None,
            "local_licensed_partner": None,
            "negative_redlines": [],
            "review_due_date": None,
            "is_active": True,
        })

    return {
        "mode": "full",
        "unlicensed_elsewhere_declared": True,
        "entities": entities,
        "licenses": licenses,
        "accounts": accounts,
    }


def _normalize_parsed_draft(raw_draft: dict) -> dict:
    """Enforce deep-water unknown defaults and schema safety on model-parsed draft JSON."""
    payload = ProfileDraftPayload.model_validate(raw_draft)
    normalized = payload.model_dump()
    for ent in normalized["entities"]:
        if not ent.get("ownership_origin"):
            ent["ownership_origin"] = "unknown"
    for acc in normalized["accounts"]:
        if not acc.get("legal_ownership_status"):
            acc["legal_ownership_status"] = "unknown"
        if not acc.get("setoff_waived_status"):
            acc["setoff_waived_status"] = "unknown"
        if not acc.get("correspondent_bank"):
            acc["correspondent_bank"] = "unknown"
    if normalized["unlicensed_elsewhere_declared"] is None:
        normalized["unlicensed_elsewhere_declared"] = True
    return normalized


async def parse_org_profile_draft(db, wid: str, form: ParseDraftInput, store=None, adapter=None) -> dict:
    """Inspect pasted profile text through EgressGate and return unpersisted draft JSON."""
    blacklist = []
    cfg = None
    if store is not None:
        raw_bl = store.values().get("FINRISK_BLACKLIST", "")
        blacklist = [w.strip() for w in raw_bl.split(",") if w.strip()]
        try:
            cfg = store.settings()
        except Exception:
            cfg = None

    endpoint = cfg.endpoint if cfg is not None else "http://127.0.0.1:11434/v1"
    gate = EgressGate(db)
    codes = gate.inspect(
        endpoint,
        {"messages": [{"role": "user", "content": form.text}]},
        provenance=form.provenance,
        sensitivity="internal",
        blacklist=blacklist,
        workspace_id=wid,
        strict_pii=True,
    )
    if codes:
        labels = {
            "restricted_str": "受限材料",
            "confidential": "机密标记",
            "sensitive_entity": "敏感名单",
            "cn_id_18": "身份证号码",
            "bank_card_16_19": "银行卡号码",
            "prompt_injection_override": "越权指令",
            "unapproved_provenance": "未脱敏来源",
        }
        raise HTTPException(
            403,
            "草稿解析已拦截：" + "、".join(labels.get(c, c) for c in codes),
        )

    if form.use_model and cfg is not None and adapter is not None:
        try:
            transport = Transport(
                db,
                cfg,
                {"provenance": form.provenance, "workspace_id": wid, "sensitivity": "internal"},
                adapter,
            )
            system_prompt = (
                "将用户粘贴的机构与通道概况文本解析为三步式配置草稿 JSON（不落库）。"
                "严格遵守：1) 仅提取文本明确提及的主体、牌照与通道；2) 未提及的深水区条款字段"
                "（ownership_origin、ops_substance_status、outsourcing_sla_status、pcg_status、"
                "legal_ownership_status、setoff_waived_status、correspondent_bank）一律填 \"unknown\"；"
                "3) 仅输出合法 JSON 对象，符合 Schema："
                + json.dumps(ProfileDraftPayload.model_json_schema(), ensure_ascii=False)
            )
            raw = await transport.completion(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": form.text},
                ],
                raw_messages=True,
                response_format={"type": "json_object"},
                temperature=0,
            )
            parsed = _normalize_parsed_draft(json.loads(unframe(raw or "")))
            return {"workspace_id": wid, "draft": parsed, "source": "model", "persisted": False}
        except PermissionError as exc:
            raise HTTPException(403, str(exc) or "草稿解析已拦截")
        except Exception:
            pass

    draft = _normalize_parsed_draft(_deterministic_parse_draft(form.text))
    return {"workspace_id": wid, "draft": draft, "source": "deterministic", "persisted": False}


def _load_current_profile(db, wid: str) -> dict:
    ws = db.execute("SELECT * FROM workspaces WHERE id=?", (wid,)).fetchone()
    if ws is None:
        raise HTTPException(404, "工作区不存在")
    entities = [dict(r) for r in db.execute("SELECT * FROM entities WHERE workspace_id=? ORDER BY rowid", (wid,))]
    licenses = [dict(r) for r in db.execute("SELECT * FROM licenses WHERE workspace_id=? ORDER BY rowid", (wid,))]
    accounts = [dict(r) for r in db.execute("SELECT * FROM accounts WHERE workspace_id=? ORDER BY rowid", (wid,))]
    return {
        "workspace": dict(ws),
        "entities": entities,
        "licenses": licenses,
        "accounts": accounts,
    }


def _entity_comparable(row: dict) -> dict:
    return {
        "name": row.get("name"),
        "entity_kind": row.get("entity_kind") or "unknown",
        "jurisdiction": row.get("jurisdiction"),
        "entity_role": row.get("entity_role") or "licensed_operating",
        "parent_entity_id": row.get("parent_entity_id"),
        "control_relation": row.get("control_relation") or "independent",
        "ownership_origin": row.get("ownership_origin"),
        "extraterritorial_flags": _parse_json_list(
            row.get("extraterritorial_flags", row.get("extraterritorial_flags_json"))
        ),
        "ops_substance_status": row.get("ops_substance_status") or "unknown",
        "outsourcing_sla_status": row.get("outsourcing_sla_status") or "unknown",
        "pcg_status": row.get("pcg_status") or "unknown",
        "is_active": bool(row.get("is_active", 1)),
    }


def _license_comparable(row: dict) -> dict:
    return {
        "entity_id": row.get("entity_id"),
        "license_kind": row.get("license_kind"),
        "scope_desc": row.get("scope_desc"),
        "valid_from": row.get("valid_from"),
        "valid_to": row.get("valid_to"),
        "renewal_due_date": row.get("renewal_due_date"),
        "volume_cap_note": row.get("volume_cap_note"),
        "is_active": bool(row.get("is_active", 1)),
    }


def _account_comparable(row: dict) -> dict:
    return {
        "name": row.get("name"),
        "account_kind": row.get("account_kind") or "unknown",
        "issuer_entity_id": row.get("issuer_entity_id"),
        "legal_holder_entity_id": row.get("legal_holder_entity_id"),
        "instruction_controller_entity_id": row.get("instruction_controller_entity_id"),
        "upstream_correspondent_entity_id": row.get("upstream_correspondent_entity_id"),
        "legal_ownership_status": row.get("legal_ownership_status") or "unknown",
        "setoff_waived_status": row.get("setoff_waived_status") or "unknown",
        "channel_status": row.get("channel_status") or "primary_active",
        "correspondent_bank": row.get("correspondent_bank"),
        "clearing_network": row.get("clearing_network"),
        "local_licensed_partner": row.get("local_licensed_partner"),
        "negative_redlines": _parse_json_list(
            row.get("negative_redlines", row.get("negative_redlines_json"))
        ),
        "review_due_date": row.get("review_due_date"),
        "is_active": bool(row.get("is_active", 1)),
    }


def _plan_profile_changes(db, wid: str, payload: ProfileDraftPayload, *, ref_day: date | None = None) -> dict:
    current = _load_current_profile(db, wid)
    today = ref_day or date.today()
    cur_entities = {e["id"]: e for e in current["entities"]}
    cur_licenses = {l["id"]: l for l in current["licenses"]}
    cur_accounts = {a["id"]: a for a in current["accounts"]}

    # Pre-assign deterministic or fresh IDs for local @refs so references resolve consistently.
    ref_to_id: dict[str, str] = {}
    planned_entities: list[tuple[str, dict, bool]] = []
    seen_entity_ids: set[str] = set()
    for ent in payload.entities:
        eid = ent.id or uuid4().hex
        if ent.id and ent.id not in cur_entities:
            raise HTTPException(404, f"主体不存在或不属于该工作区：{ent.id}")
        if ent.ref:
            ref_to_id[ent.ref] = eid
        seen_entity_ids.add(eid)
        planned_entities.append((eid, ent.model_dump(), ent.id is None))

    def resolve_ent_ref(val: str | None) -> str | None:
        if not val:
            return None
        resolved = ref_to_id.get(val, val)
        if resolved not in cur_entities and resolved not in seen_entity_ids:
            raise HTTPException(422, f"引用的主体不存在：{val}")
        return resolved

    # Resolve entity parent references
    final_entities_map: dict[str, dict] = {}
    if payload.mode == "patch":
        for eid, row in cur_entities.items():
            final_entities_map[eid] = _entity_comparable(row) | {"id": eid}
    else:
        for eid, row in cur_entities.items():
            if eid not in seen_entity_ids and row.get("is_active", 1):
                final_entities_map[eid] = _entity_comparable(row) | {"id": eid, "is_active": False}
            elif eid not in seen_entity_ids:
                final_entities_map[eid] = _entity_comparable(row) | {"id": eid}

    for eid, data, _ in planned_entities:
        data = dict(data)
        data["parent_entity_id"] = resolve_ent_ref(data.get("parent_entity_id"))
        final_entities_map[eid] = _entity_comparable(data) | {"id": eid}

    # Resolve licenses
    final_licenses_map: dict[str, dict] = {}
    seen_license_ids: set[str] = set()
    if payload.mode == "patch":
        for lid, row in cur_licenses.items():
            final_licenses_map[lid] = _license_comparable(row) | {"id": lid}
    else:
        for lid, row in cur_licenses.items():
            final_licenses_map[lid] = _license_comparable(row) | {"id": lid, "is_active": False}

    for lic in payload.licenses:
        lid = lic.id or uuid4().hex
        if lic.id and lic.id not in cur_licenses:
            raise HTTPException(404, f"牌照不存在或不属于该工作区：{lic.id}")
        seen_license_ids.add(lid)
        data = lic.model_dump()
        data["entity_id"] = resolve_ent_ref(data["entity_id"])
        final_licenses_map[lid] = _license_comparable(data) | {"id": lid}

    # Resolve accounts
    final_accounts_map: dict[str, dict] = {}
    seen_account_ids: set[str] = set()
    if payload.mode == "patch":
        for aid, row in cur_accounts.items():
            final_accounts_map[aid] = _account_comparable(row) | {"id": aid}
    else:
        for aid, row in cur_accounts.items():
            final_accounts_map[aid] = _account_comparable(row) | {"id": aid, "is_active": False}

    for acc in payload.accounts:
        aid = acc.id or uuid4().hex
        if acc.id and acc.id not in cur_accounts:
            raise HTTPException(404, f"通道账户不存在或不属于该工作区：{acc.id}")
        seen_account_ids.add(aid)
        data = acc.model_dump()
        for fk in (
            "issuer_entity_id",
            "legal_holder_entity_id",
            "instruction_controller_entity_id",
            "upstream_correspondent_entity_id",
        ):
            data[fk] = resolve_ent_ref(data.get(fk))
        final_accounts_map[aid] = _account_comparable(data) | {"id": aid}

    # Workspace-level flag
    old_unlicensed = bool(current["workspace"].get("unlicensed_elsewhere_declared", 1))
    new_unlicensed = (
        old_unlicensed
        if payload.unlicensed_elsewhere_declared is None
        else bool(payload.unlicensed_elsewhere_declared)
    )

    diffs: list[dict] = []
    if old_unlicensed != new_unlicensed:
        diffs.append({
            "object_type": "workspace",
            "object_id": wid,
            "object_name": current["workspace"]["name"],
            "change_type": "modified",
            "field": "unlicensed_elsewhere_declared",
            "field_label": FIELD_LABELS["unlicensed_elsewhere_declared"],
            "before": old_unlicensed,
            "after": new_unlicensed,
        })

    affected_entity_ids: set[str] = set()
    affected_license_ids: set[str] = set()
    affected_account_ids: set[str] = set()
    impact_reasons: dict[str, list[str]] = {}

    def record_reason(key: str, reason: str):
        impact_reasons.setdefault(key, [])
        if reason not in impact_reasons[key]:
            impact_reasons[key].append(reason)

    # Entity diffs
    for eid, after in final_entities_map.items():
        before = _entity_comparable(cur_entities[eid]) if eid in cur_entities else None
        if before is None:
            diffs.append({
                "object_type": "entity",
                "object_id": eid,
                "object_name": after["name"],
                "change_type": "added",
                "field": "record",
                "field_label": "新增主体",
                "before": None,
                "after": after,
            })
        else:
            for field, after_val in after.items():
                if field == "id":
                    continue
                before_val = before.get(field)
                if before_val != after_val:
                    ctype = "deactivated" if field == "is_active" and before_val and not after_val else "modified"
                    diffs.append({
                        "object_type": "entity",
                        "object_id": eid,
                        "object_name": after["name"],
                        "change_type": ctype,
                        "field": field,
                        "field_label": FIELD_LABELS.get(field, field),
                        "before": before_val,
                        "after": after_val,
                    })
            if before["is_active"] and not after["is_active"]:
                affected_entity_ids.add(eid)
                record_reason(eid, f"主体「{after['name']}」已停用")

    # License diffs
    for lid, after in final_licenses_map.items():
        before = _license_comparable(cur_licenses[lid]) if lid in cur_licenses else None
        if before is None:
            diffs.append({
                "object_type": "license",
                "object_id": lid,
                "object_name": after["license_kind"],
                "change_type": "added",
                "field": "record",
                "field_label": "新增牌照",
                "before": None,
                "after": after,
            })
        else:
            for field, after_val in after.items():
                if field == "id":
                    continue
                before_val = before.get(field)
                if before_val != after_val:
                    ctype = "deactivated" if field == "is_active" and before_val and not after_val else "modified"
                    diffs.append({
                        "object_type": "license",
                        "object_id": lid,
                        "object_name": after["license_kind"],
                        "change_type": ctype,
                        "field": field,
                        "field_label": FIELD_LABELS.get(field, field),
                        "before": before_val,
                        "after": after_val,
                    })
            restrictive = False
            if before["is_active"] and not after["is_active"]:
                restrictive = True
                record_reason(after["entity_id"], f"牌照「{after['license_kind']}」已停用")
            if before["scope_desc"] and after["scope_desc"] != before["scope_desc"]:
                restrictive = True
                record_reason(after["entity_id"], f"牌照「{after['license_kind']}」许可范围已调整")
            if before["valid_to"] and after["valid_to"] and after["valid_to"] < before["valid_to"]:
                restrictive = True
                record_reason(after["entity_id"], f"牌照「{after['license_kind']}」有效期缩短")
            if restrictive:
                affected_license_ids.add(lid)
                if after["entity_id"]:
                    affected_entity_ids.add(after["entity_id"])

    # Account diffs
    for aid, after in final_accounts_map.items():
        before = _account_comparable(cur_accounts[aid]) if aid in cur_accounts else None
        if before is None:
            diffs.append({
                "object_type": "account",
                "object_id": aid,
                "object_name": after["name"],
                "change_type": "added",
                "field": "record",
                "field_label": "新增通道账户",
                "before": None,
                "after": after,
            })
        else:
            for field, after_val in after.items():
                if field == "id":
                    continue
                before_val = before.get(field)
                if before_val != after_val:
                    ctype = "deactivated" if field == "is_active" and before_val and not after_val else "modified"
                    diffs.append({
                        "object_type": "account",
                        "object_id": aid,
                        "object_name": after["name"],
                        "change_type": ctype,
                        "field": field,
                        "field_label": FIELD_LABELS.get(field, field),
                        "before": before_val,
                        "after": after_val,
                    })
            restrictive = False
            if before["is_active"] and not after["is_active"]:
                restrictive = True
                record_reason(aid, f"通道账户「{after['name']}」已停用")
            added_redlines = sorted(set(after["negative_redlines"]) - set(before["negative_redlines"]))
            if added_redlines:
                restrictive = True
                record_reason(aid, f"通道「{after['name']}」新增禁入红线：{'、'.join(added_redlines)}")
            if before["channel_status"] == "primary_active" and after["channel_status"] == "signed_unverified":
                restrictive = True
                record_reason(aid, f"通道「{after['name']}」降级为已签约待验证")
            if restrictive:
                affected_account_ids.add(aid)
                for fk in ("legal_holder_entity_id", "instruction_controller_entity_id", "upstream_correspondent_entity_id"):
                    if after.get(fk):
                        affected_entity_ids.add(after[fk])
                        for r in impact_reasons.get(aid, []):
                            record_reason(after[fk], r)

    # Shared underlying dependency detection across active accounts
    active_accounts = [a for a in final_accounts_map.values() if a["is_active"]]
    shared_dependency_warnings: list[dict] = []
    for dep_field in ("correspondent_bank", "local_licensed_partner"):
        groups: dict[str, list[dict]] = {}
        for acc in active_accounts:
            dep_val = _norm_dep(acc.get(dep_field))
            if dep_val:
                groups.setdefault(dep_val.casefold(), []).append((dep_val, acc))
        for items in groups.values():
            if len(items) >= 2:
                dep_display = items[0][0]
                accs = [a for _, a in items]
                names = [a["name"] for a in accs]
                shared_dependency_warnings.append({
                    "code": "shared_underlying_dependency",
                    "label": "共用底层清算行或合作机构",
                    "dependency_kind": dep_field,
                    "dependency_name": dep_display,
                    "account_ids": [a["id"] for a in accs],
                    "account_names": names,
                    "message": (
                        f"共用底层清算行或合作机构：{dep_display}（涉及通道：{'、'.join(names)}），"
                        "上游机构单点策略收紧可能同时影响多条业务通道。"
                    ),
                })

    # Expiry reminders (<= 30 days or already expired)
    expiry_reminders: list[dict] = []
    for lic in final_licenses_map.values():
        if not lic["is_active"]:
            continue
        for field_name in ("renewal_due_date", "valid_to"):
            due_str = lic.get(field_name)
            if not due_str:
                continue
            try:
                due_d = date.fromisoformat(due_str[:10])
            except ValueError:
                continue
            delta = (due_d - today).days
            if delta <= 30:
                expiry_reminders.append({
                    "label": "证照续期与协议年审提醒",
                    "object_type": "license",
                    "object_id": lic["id"],
                    "object_name": lic["license_kind"],
                    "date_field": field_name,
                    "due_date": due_str[:10],
                    "days_remaining": delta,
                    "expired": delta < 0,
                    "message": (
                        f"牌照「{lic['license_kind']}」{FIELD_LABELS.get(field_name, field_name)}为 {due_str[:10]}"
                        + (f"（已超期 {abs(delta)} 天）" if delta < 0 else f"（距今仅剩 {delta} 天）")
                    ),
                })
    for acc in active_accounts:
        due_str = acc.get("review_due_date")
        if not due_str:
            continue
        try:
            due_d = date.fromisoformat(due_str[:10])
        except ValueError:
            continue
        delta = (due_d - today).days
        if delta <= 30:
            expiry_reminders.append({
                "label": "证照续期与协议年审提醒",
                "object_type": "account",
                "object_id": acc["id"],
                "object_name": acc["name"],
                "date_field": "review_due_date",
                "due_date": due_str[:10],
                "days_remaining": delta,
                "expired": delta < 0,
                "message": (
                    f"通道「{acc['name']}」协议年审日为 {due_str[:10]}"
                    + (f"（已超期 {abs(delta)} 天）" if delta < 0 else f"（距今仅剩 {delta} 天）")
                ),
            })

    # Impact scan on corridors and finalized assessments
    affected_corridors: list[dict] = []
    affected_flow_ids: set[str] = set()
    if affected_entity_ids or affected_account_ids:
        corridor_rows = [
            dict(r) for r in db.execute("SELECT * FROM corridors WHERE workspace_id=? ORDER BY rowid", (wid,))
        ]
        flow_rows = [
            dict(r) for r in db.execute("SELECT * FROM flows WHERE workspace_id=? ORDER BY rowid", (wid,))
        ]
        flows_by_corridor: dict[str, list[dict]] = {}
        for fl in flow_rows:
            flows_by_corridor.setdefault(fl["corridor_id"], []).append(fl)
        for cor in corridor_rows:
            reasons: list[str] = []
            if cor.get("owner_entity_id") in affected_entity_ids:
                reasons.extend(impact_reasons.get(cor["owner_entity_id"], ["所属主体资质或通道变更"]))
            for fl in flows_by_corridor.get(cor["id"], []):
                hit = False
                if fl.get("via_account_id") in affected_account_ids:
                    hit = True
                    reasons.extend(impact_reasons.get(fl["via_account_id"], ["经由通道变更"]))
                for col in ("from_entity_id", "to_entity_id"):
                    if fl.get(col) in affected_entity_ids:
                        hit = True
                        reasons.extend(impact_reasons.get(fl[col], ["关联主体变更"]))
                if hit:
                    affected_flow_ids.add(fl["id"])
            if reasons:
                dedup = list(dict.fromkeys(reasons))
                affected_corridors.append({
                    "id": cor["id"],
                    "name": cor["name"],
                    "owner_entity_id": cor.get("owner_entity_id"),
                    "reason": "；".join(dedup),
                })

    affected_assessments: list[dict] = []
    if affected_entity_ids or affected_account_ids or affected_flow_ids:
        finalized_rows = [
            dict(r)
            for r in db.execute(
                "SELECT id, assessment_date, snapshot_json FROM assessments WHERE workspace_id=? AND status='finalized' ORDER BY rowid DESC",
                (wid,),
            )
        ]
        for asmt in finalized_rows:
            issues = [
                dict(r)
                for r in db.execute(
                    "SELECT id, entity_id, flow_id, summary FROM assessment_issues WHERE assessment_id=? ORDER BY rowid",
                    (asmt["id"],),
                )
            ]
            reasons = []
            primary_issue_id = None
            for iss in issues:
                if iss["entity_id"] in affected_entity_ids:
                    primary_issue_id = primary_issue_id or iss["id"]
                    reasons.extend(impact_reasons.get(iss["entity_id"], ["风险承受主体资质或通道变更"]))
                if iss.get("flow_id") in affected_flow_ids:
                    primary_issue_id = primary_issue_id or iss["id"]
                    reasons.append("评估关联资金路径受本次变更影响")
            if reasons:
                snap = json.loads(asmt["snapshot_json"] or "{}")
                affected_assessments.append({
                    "id": asmt["id"],
                    "assessment_date": asmt["assessment_date"],
                    "title": snap.get("question", "")[:80],
                    "primary_issue_id": primary_issue_id,
                    "reason": "；".join(dict.fromkeys(reasons)),
                })

    impact_summary = {
        "has_restrictive_changes": bool(affected_entity_ids or affected_license_ids or affected_account_ids),
        "affected_entity_ids": sorted(affected_entity_ids),
        "affected_license_ids": sorted(affected_license_ids),
        "affected_account_ids": sorted(affected_account_ids),
        "affected_corridors": affected_corridors,
        "affected_assessments": affected_assessments,
    }

    return {
        "workspace_id": wid,
        "unlicensed_elsewhere_declared": new_unlicensed,
        "final_entities": list(final_entities_map.values()),
        "final_licenses": list(final_licenses_map.values()),
        "final_accounts": list(final_accounts_map.values()),
        "cur_entities": cur_entities,
        "cur_licenses": cur_licenses,
        "cur_accounts": cur_accounts,
        "diffs": diffs,
        "shared_dependency_warnings": shared_dependency_warnings,
        "expiry_reminders": expiry_reminders,
        "impact_summary": impact_summary,
    }


def preview_profile_diff(db, wid: str, payload: ProfileDraftPayload, *, ref_day: date | None = None) -> dict:
    plan = _plan_profile_changes(db, wid, payload, ref_day=ref_day)
    return {
        "workspace_id": wid,
        "diffs": plan["diffs"],
        "shared_dependency_warnings": plan["shared_dependency_warnings"],
        "expiry_reminders": plan["expiry_reminders"],
        "impact_summary": plan["impact_summary"],
    }


def commit_profile_snapshot(db, wid: str, payload: ProfileCommitInput) -> dict:
    eff_day = payload.effective_date or date.today().isoformat()
    ref_day = date.fromisoformat(eff_day)
    created_at = _utc_now()
    with atomic(db):
        plan = _plan_profile_changes(db, wid, payload, ref_day=ref_day)

        # 1. Upsert entities (insert/update first without parent_entity_id if needed, or in order)
        cur_entities = plan["cur_entities"]
        for ent in plan["final_entities"]:
            flags_json = json.dumps(ent["extraterritorial_flags"], ensure_ascii=False)
            if ent["id"] in cur_entities:
                db.execute(
                    """UPDATE entities SET name=?, entity_kind=?, jurisdiction=?,
                       entity_role=?, parent_entity_id=?, control_relation=?,
                       ownership_origin=?, extraterritorial_flags_json=?,
                       ops_substance_status=?, outsourcing_sla_status=?,
                       pcg_status=?, is_active=?
                       WHERE workspace_id=? AND id=?""",
                    (
                        ent["name"],
                        ent["entity_kind"],
                        ent["jurisdiction"],
                        ent["entity_role"],
                        ent["parent_entity_id"],
                        ent["control_relation"],
                        ent["ownership_origin"],
                        flags_json,
                        ent["ops_substance_status"],
                        ent["outsourcing_sla_status"],
                        ent["pcg_status"],
                        1 if ent["is_active"] else 0,
                        wid,
                        ent["id"],
                    ),
                )
            else:
                db.execute(
                    """INSERT INTO entities(
                        id, workspace_id, name, entity_kind, jurisdiction,
                        entity_role, parent_entity_id, control_relation,
                        ownership_origin, extraterritorial_flags_json,
                        ops_substance_status, outsourcing_sla_status,
                        pcg_status, is_active
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        ent["id"],
                        wid,
                        ent["name"],
                        ent["entity_kind"],
                        ent["jurisdiction"],
                        ent["entity_role"],
                        ent["parent_entity_id"],
                        ent["control_relation"],
                        ent["ownership_origin"],
                        flags_json,
                        ent["ops_substance_status"],
                        ent["outsourcing_sla_status"],
                        ent["pcg_status"],
                        1 if ent["is_active"] else 0,
                    ),
                )

        # 2. Upsert licenses
        cur_licenses = plan["cur_licenses"]
        for lic in plan["final_licenses"]:
            if lic["id"] in cur_licenses:
                db.execute(
                    """UPDATE licenses SET entity_id=?, license_kind=?, scope_desc=?,
                       valid_from=?, valid_to=?, renewal_due_date=?, volume_cap_note=?, is_active=?
                       WHERE workspace_id=? AND id=?""",
                    (
                        lic["entity_id"],
                        lic["license_kind"],
                        lic["scope_desc"],
                        lic["valid_from"],
                        lic["valid_to"],
                        lic["renewal_due_date"],
                        lic["volume_cap_note"],
                        1 if lic["is_active"] else 0,
                        wid,
                        lic["id"],
                    ),
                )
            else:
                db.execute(
                    """INSERT INTO licenses(
                        id, workspace_id, entity_id, license_kind, scope_desc,
                        valid_from, valid_to, renewal_due_date, volume_cap_note, is_active
                    ) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (
                        lic["id"],
                        wid,
                        lic["entity_id"],
                        lic["license_kind"],
                        lic["scope_desc"],
                        lic["valid_from"],
                        lic["valid_to"],
                        lic["renewal_due_date"],
                        lic["volume_cap_note"],
                        1 if lic["is_active"] else 0,
                    ),
                )

        # 3. Upsert accounts
        cur_accounts = plan["cur_accounts"]
        for acc in plan["final_accounts"]:
            redlines_json = json.dumps(acc["negative_redlines"], ensure_ascii=False)
            if acc["id"] in cur_accounts:
                db.execute(
                    """UPDATE accounts SET name=?, account_kind=?,
                       issuer_entity_id=?, legal_holder_entity_id=?,
                       instruction_controller_entity_id=?, upstream_correspondent_entity_id=?,
                       legal_ownership_status=?, setoff_waived_status=?,
                       channel_status=?, correspondent_bank=?, clearing_network=?,
                       local_licensed_partner=?, negative_redlines_json=?,
                       review_due_date=?, is_active=?
                       WHERE workspace_id=? AND id=?""",
                    (
                        acc["name"],
                        acc["account_kind"],
                        acc["issuer_entity_id"],
                        acc["legal_holder_entity_id"],
                        acc["instruction_controller_entity_id"],
                        acc["upstream_correspondent_entity_id"],
                        acc["legal_ownership_status"],
                        acc["setoff_waived_status"],
                        acc["channel_status"],
                        acc["correspondent_bank"],
                        acc["clearing_network"],
                        acc["local_licensed_partner"],
                        redlines_json,
                        acc["review_due_date"],
                        1 if acc["is_active"] else 0,
                        wid,
                        acc["id"],
                    ),
                )
            else:
                db.execute(
                    """INSERT INTO accounts(
                        id, workspace_id, name, account_kind,
                        issuer_entity_id, legal_holder_entity_id,
                        instruction_controller_entity_id, upstream_correspondent_entity_id,
                        legal_ownership_status, setoff_waived_status,
                        channel_status, correspondent_bank, clearing_network,
                        local_licensed_partner, negative_redlines_json,
                        review_due_date, is_active
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        acc["id"],
                        wid,
                        acc["name"],
                        acc["account_kind"],
                        acc["issuer_entity_id"],
                        acc["legal_holder_entity_id"],
                        acc["instruction_controller_entity_id"],
                        acc["upstream_correspondent_entity_id"],
                        acc["legal_ownership_status"],
                        acc["setoff_waived_status"],
                        acc["channel_status"],
                        acc["correspondent_bank"],
                        acc["clearing_network"],
                        acc["local_licensed_partner"],
                        redlines_json,
                        acc["review_due_date"],
                        1 if acc["is_active"] else 0,
                    ),
                )

        # 4. Create immutable snapshot
        rev_no = (
            db.execute(
                "SELECT COALESCE(MAX(revision_no), 0) + 1 FROM org_profile_snapshots WHERE workspace_id=?",
                (wid,),
            ).fetchone()[0]
        )
        same_day = (
            db.execute(
                "SELECT COUNT(*) FROM org_profile_snapshots WHERE workspace_id=? AND effective_date=?",
                (wid, eff_day),
            ).fetchone()[0]
        )
        display_label = f"{eff_day} 生效版" if same_day == 0 else f"{eff_day} 生效版（修订 {same_day + 1}）"

        snapshot_payload = {
            "entities": [dict(r) for r in db.execute("SELECT * FROM entities WHERE workspace_id=? ORDER BY rowid", (wid,))],
            "licenses": [dict(r) for r in db.execute("SELECT * FROM licenses WHERE workspace_id=? ORDER BY rowid", (wid,))],
            "accounts": [dict(r) for r in db.execute("SELECT * FROM accounts WHERE workspace_id=? ORDER BY rowid", (wid,))],
            "unlicensed_elsewhere_declared": plan["unlicensed_elsewhere_declared"],
        }
        snapshot_json = json.dumps(snapshot_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        snapshot_sha256 = hashlib.sha256(snapshot_json.encode()).hexdigest()
        snapshot_id = uuid4().hex
        diff_json = json.dumps(
            {
                "diffs": plan["diffs"],
                "shared_dependency_warnings": plan["shared_dependency_warnings"],
                "expiry_reminders": plan["expiry_reminders"],
                "impact_summary": plan["impact_summary"],
            },
            ensure_ascii=False,
        )
        db.execute(
            """INSERT INTO org_profile_snapshots(
                snapshot_id, workspace_id, revision_no, effective_date, display_label,
                snapshot_json, snapshot_sha256, diff_json, change_basis, created_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                snapshot_id,
                wid,
                rev_no,
                eff_day,
                display_label,
                snapshot_json,
                snapshot_sha256,
                diff_json,
                payload.change_basis,
                created_at,
            ),
        )
        db.execute(
            "UPDATE workspaces SET active_snapshot_id=?, onboarding_completed=1, unlicensed_elsewhere_declared=? WHERE id=?",
            (snapshot_id, 1 if plan["unlicensed_elsewhere_declared"] else 0, wid),
        )

        confirmed_proposal_id: str | None = None
        if payload.source_proposal_id:
            prop_row = db.execute(
                """SELECT p.id, p.status, p.proposal_route, s.workspace_id
                   FROM fact_proposals p JOIN sessions s ON s.id = p.session_id
                   WHERE p.id=?""",
                (payload.source_proposal_id,),
            ).fetchone()
            if (
                prop_row is None
                or prop_row["workspace_id"] != wid
                or prop_row["proposal_route"] != "profile_unknown_fill"
                or prop_row["status"] == "ignored"
            ):
                raise HTTPException(409, "所关联的待确认提案无效或不属于当前机构档案")
            if prop_row["status"] == "pending":
                db.execute(
                    "UPDATE fact_proposals SET status='confirmed', resolved_refs_json=? WHERE id=?",
                    (json.dumps({"snapshot_id": snapshot_id}, ensure_ascii=False), payload.source_proposal_id),
                )
            confirmed_proposal_id = payload.source_proposal_id

        # 5. Flag impacted finalized assessments & optionally create review actions
        created_action_ids: list[str] = []
        affected_assessments = plan["impact_summary"]["affected_assessments"]
        affected_corridors = plan["impact_summary"]["affected_corridors"]
        corridor_names = "、".join(c["name"] for c in affected_corridors)
        for item in affected_assessments:
            db.execute(
                "UPDATE assessments SET profile_updated_since_finalized=1 WHERE id=?",
                (item["id"],),
            )
            if payload.create_review_actions and item.get("primary_issue_id"):
                act_id = uuid4().hex
                desc = f"机构档案变更复核（{display_label}）：{item['reason']}"
                if corridor_names:
                    desc += f"；受影响业务路径：{corridor_names}"
                db.execute(
                    """INSERT INTO actions(id, workspace_id, issue_id, description, owner_role, status)
                       VALUES (?,?,?,?,?,?)""",
                    (act_id, wid, item["primary_issue_id"], desc, "mlro_compliance", "open"),
                )
                created_action_ids.append(act_id)

    return {
        "workspace_id": wid,
        "snapshot_id": snapshot_id,
        "revision_no": rev_no,
        "effective_date": eff_day,
        "display_label": display_label,
        "snapshot_sha256": snapshot_sha256,
        "change_basis": payload.change_basis,
        "onboarding_completed": 1,
        "diffs": plan["diffs"],
        "shared_dependency_warnings": plan["shared_dependency_warnings"],
        "expiry_reminders": plan["expiry_reminders"],
        "impact_summary": plan["impact_summary"],
        "created_action_ids": created_action_ids,
        "confirmed_proposal_id": confirmed_proposal_id,
    }


def read_capabilities(raw):
    caps = dict(DEFAULT_CONTROL_CAPABILITIES)
    try:
        parsed = normalize_capabilities(json.loads(raw or "{}"))
    except ValueError:
        return caps
    if isinstance(parsed, dict):
        for key in CONTROL_CAPABILITY_KEYS:
            value = parsed.get(key)
            if isinstance(value, str) and value in CAPABILITY_STATUS_LABELS:
                caps[key] = value
    return caps


def get_risk_controls(db, wid: str) -> dict:
    if db.execute("SELECT 1 FROM workspaces WHERE id=?", (wid,)).fetchone() is None:
        raise HTTPException(404, "工作区不存在")
    row = db.execute("SELECT * FROM workspace_risk_controls WHERE workspace_id=?", (wid,)).fetchone()
    if row is None:
        return {
            "workspace_id": wid,
            "control_capabilities": dict(DEFAULT_CONTROL_CAPABILITIES),
            "allow_prefunding": "unknown",
            "max_float_days_limit": None,
            "daily_ledger_reconciliation": "unknown",
            "escalation_threshold_note": None,
            "standard_contract_role": "unknown",
            "updated_at": None,
        }
    record = dict(row)
    return {
        "workspace_id": wid,
        "control_capabilities": read_capabilities(record["control_capabilities_json"]),
        "allow_prefunding": record["allow_prefunding"],
        "max_float_days_limit": record["max_float_days_limit"],
        "daily_ledger_reconciliation": record["daily_ledger_reconciliation"],
        "escalation_threshold_note": record["escalation_threshold_note"],
        "standard_contract_role": record["standard_contract_role"],
        "updated_at": record["updated_at"],
    }


def upsert_risk_controls(db, wid: str, form: RiskControlsInput) -> dict:
    if db.execute("SELECT 1 FROM workspaces WHERE id=?", (wid,)).fetchone() is None:
        raise HTTPException(404, "工作区不存在")
    ts = _utc_now()
    caps_json = json.dumps(form.control_capabilities, ensure_ascii=False, sort_keys=True)
    with atomic(db):
        db.execute(
            """INSERT INTO workspace_risk_controls(
                workspace_id, control_capabilities_json, allow_prefunding,
                max_float_days_limit, daily_ledger_reconciliation,
                escalation_threshold_note, standard_contract_role, updated_at
            ) VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(workspace_id) DO UPDATE SET
                control_capabilities_json=excluded.control_capabilities_json,
                allow_prefunding=excluded.allow_prefunding,
                max_float_days_limit=excluded.max_float_days_limit,
                daily_ledger_reconciliation=excluded.daily_ledger_reconciliation,
                escalation_threshold_note=excluded.escalation_threshold_note,
                standard_contract_role=excluded.standard_contract_role,
                updated_at=excluded.updated_at""",
            (
                wid,
                caps_json,
                form.allow_prefunding,
                form.max_float_days_limit,
                form.daily_ledger_reconciliation,
                form.escalation_threshold_note,
                form.standard_contract_role,
                ts,
            ),
        )
    return get_risk_controls(db, wid)
