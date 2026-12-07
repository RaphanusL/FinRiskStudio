"""Render two local text downloads. Merchant projection never queries internal records."""

import json
from typing import Literal

from fastapi import HTTPException

from .context_assembler import linked_evidence
from .progressive import ENUM_LABELS
from .db import snapshot_data
from .egress import EgressGate
from .governance import one, rows
from .private_knowledge import private_metadata
from .proposals import Closed, Text


class Export(Closed):
    audience: Literal["merchant_brief", "internal_memo"]
    merchant_doc_requests: list[Text] | None = None


def export_text(db, aid, form, blacklist=()):
    if form.audience == "merchant_brief":
        with db.merchant_projection():
            return _render_text(db, aid, form, blacklist)
    return _render_text(db, aid, form, blacklist)


def _render_text(db, aid, form, blacklist):
    gate = EgressGate(db)
    if form.audience == "merchant_brief":
        row = one(
            db,
            """SELECT workspace_id,status,json_extract(snapshot_json,'$.client_advisories') advisories,
            json_extract(snapshot_json,'$.merchant_doc_requests') requests FROM assessments WHERE id=?""",
            (aid,),
        )
        if row["status"] != "finalized":
            raise HTTPException(409, "请先定稿再导出对客简报")
        lines = ["商户配合事项"]
        for advice in json.loads(row["advisories"] or "[]"):
            for field in ("summary", "merchant_impact", "suggested_client_adjustment"):
                if isinstance(advice.get(field), str):
                    lines.append(advice[field])
        docs = form.merchant_doc_requests
        lines.extend(
            [
                "",
                "需商户配合提交单证清单",
                *(docs if docs is not None else json.loads(row["requests"] or "[]")),
            ]
        )
        result = "\n".join(lines)
        codes = gate.inspect(
            "https://merchant.invalid",
            {"text": result},
            provenance="manually_redacted",
            workspace_id=row["workspace_id"],
            blacklist=blacklist,
            merchant=True,
        )
    else:
        row = one(db, "SELECT * FROM assessments WHERE id=?", (aid,))
        if row["status"] != "finalized":
            raise HTTPException(409, "请先定稿再导出内部备忘录")
        wid = row["workspace_id"]
        workspace_name = one(db, "SELECT name FROM workspaces WHERE id=?", (wid,))["name"]
        snap = snapshot_data(row["snapshot_json"])
        scope = snap.get("disclosure_scope") or {}
        gate_order = {"hard_block": 0, "verify_before_launch": 1, "commercial_mitigation": 2, "routine_check": 3}
        issues = sorted(
            rows(db, "SELECT * FROM assessment_issues WHERE assessment_id=? ORDER BY rowid", (aid,)),
            key=lambda item: gate_order.get(item.get("gate_effect"), 4),
        )
        decisions = rows(
            db,
            "SELECT d.* FROM decisions d JOIN assessment_issues i ON i.id=d.issue_id WHERE i.assessment_id=?",
            (aid,),
        )
        actions = rows(
            db,
            "SELECT a.* FROM actions a JOIN assessment_issues i ON i.id=a.issue_id WHERE i.assessment_id=?",
            (aid,),
        )
        controls = rows(db, "SELECT * FROM controls WHERE workspace_id=?", (wid,))
        tests = rows(db, "SELECT * FROM control_tests WHERE workspace_id=?", (wid,))
        refs = set(scope.get("evidence_ids", []))
        refs.update(item["evidence_id"] for item in controls + tests if item["evidence_id"])
        refs.update(item["closing_evidence_id"] for item in actions if item["closing_evidence_id"])
        metadata = rows(
            db,
            "SELECT sensitivity FROM evidences WHERE workspace_id=? AND id IN (SELECT value FROM json_each(?))",
            (wid, json.dumps(sorted(refs))),
        )
        metadata.extend(linked_evidence(db, wid, scope.get("facts", []), scope.get("controls", [])))
        metadata.extend(private_metadata(db, wid, scope))
        if not scope:
            # Older turns do not record which workspace materials they used.
            metadata.extend(
                rows(
                    db,
                    "SELECT sensitivity FROM evidences WHERE workspace_id=? AND sensitivity='restricted_str' LIMIT 1",
                    (wid,),
                )
            )
        names = {
            r["id"]: r["name"] for r in rows(db, "SELECT id,name FROM entities WHERE workspace_id=?", (wid,))
        }
        names.update({r["id"]: r["name"] for r in controls})
        names.update({r["id"]: r["summary"] or r["issue_category"] for r in issues})
        names.update(
            {
                r["id"]: r["description"]
                for r in rows(
                    db,
                    "SELECT id,description FROM evidences WHERE workspace_id=? "
                    "AND id IN (SELECT value FROM json_each(?))",
                    (wid, json.dumps(sorted(refs))),
                )
            }
        )
        labels = {
            **ENUM_LABELS,
            "unknown": "待核",
            "verified_effective_in_scope": "范围内有效",
            "unverified": "未核验",
            "deficient": "存在缺陷",
            "inconclusive": "结论不足",
            "evidence_expired": "证据失效",
            "correct_ai_error": "纠正 AI 判断",
            "reassess_with_new_facts": "依据新事实重评",
            "accept_lawful_residual_risk": "接受合法残余风险",
            "approve_internal_policy_exception": "批准内部政策例外",
            "defer_or_reject_business": "暂缓或拒绝业务",
            "open": "待处理",
            "in_progress": "处理中",
            "closed": "已结项",
            "cancelled": "已取消",
            "reperformance": "重新执行",
            "sampling": "抽样",
            "walkthrough": "穿行测试",
            "inquiry_only": "仅询问",
        }
        version_note = (
            f"修订版 {row['id']}（修订自 {row['prev_assessment_id']}）"
            if row["prev_assessment_id"]
            else f"初版 {row['id']}"
        )
        lines = [
            "内部风控备忘录",
            "工作区：" + workspace_name,
            "评估基准日：" + row["assessment_date"],
            "快照版本：" + version_note,
            "定稿指纹 " + row["snapshot_sha256"],
            "",
            snap.get("question", ""),
            snap.get("answer", ""),
            *snap.get("review_notes", []),
        ]
        context = snap.get("turn_context") or {}
        prior = context.get("prior_private_references") or {}
        for key, heading in (("workspace_private_knowledge", "评估引用的机构私有口径"),
                             ("stale_private_knowledge_alerts", "评估时超期需复核（仅提醒）")):
            references = {r["id"]: r for r in prior.get(key, []) + context.get(key, [])}
            if references:
                lines.extend(["", heading])
            for ref in references.values():
                lines.append(f"{ref['title']}（版本 {ref['id']}，复核日 {ref['review_due_date']}）")
                if key == "workspace_private_knowledge":
                    lines.extend(["适用前提：" + ref["applicability_conditions"], ref["body"]])
        for title, records, fields in (
            (
                "风险议题",
                issues,
                {
                    "summary": "摘要",
                    "issue_category": "类别",
                    "entity_id": "承受主体",
                    "risk_domain": "风险领域",
                    "liability_bearer": "责任归属",
                    "gate_effect": "门控",
                    "owner_role": "负责角色",
                    "severity": "严重性",
                    "evidence_sufficiency": "证据充分性",
                    "action_priority": "优先级",
                    "control_id": "控制",
                },
            ),
            (
                "正式决策",
                decisions,
                {"issue_id": "议题", "decision_kind": "决定", "rationale": "依据", "recorded_at": "记录时间"},
            ),
            (
                "工作区当前控制",
                controls,
                {
                    "name": "控制",
                    "scope_desc": "适用范围",
                    "implementation_status": "实施状态",
                    "verification_conclusion": "验证结论",
                    "evidence_id": "证据",
                    "last_verified_at": "测试日期",
                    "review_due_date": "复核日",
                },
            ),
            (
                "控制抽样记录",
                tests,
                {
                    "control_id": "控制",
                    "tested_at": "日期",
                    "test_method": "方法",
                    "scope_covered": "实测范围",
                    "sample_size": "样本数",
                    "conclusion": "结论",
                    "findings_note": "发现",
                    "evidence_id": "证据",
                },
            ),
            (
                "当前整改待办",
                actions,
                {
                    "issue_id": "议题",
                    "description": "事项",
                    "owner_role": "负责角色",
                    "owner": "负责人",
                    "due_date": "截止日",
                    "status": "状态",
                    "closing_evidence_id": "结项证据",
                    "resolution_note": "处理说明",
                    "closed_at": "结项时间",
                },
            ),
        ):
            lines.extend(["", title])
            for record in records:
                lines.append(
                    " · ".join(
                        label + "：" + str(names.get(value, labels.get(value, value)))
                        for key, label in fields.items()
                        if (value := record.get(key)) is not None
                    )
                )
            if not records:
                lines.append("暂无记录")
        advisories = snap.get("client_advisories") or []
        lines.extend(["", "对客方案提示"])
        if advisories:
            for advice in advisories:
                parts = [
                    advice.get(field)
                    for field in ("summary", "merchant_impact", "suggested_client_adjustment")
                    if isinstance(advice.get(field), str) and advice.get(field)
                ]
                if parts:
                    lines.append(" · ".join(parts))
        else:
            lines.append("暂无记录")
        doc_requests = snap.get("merchant_doc_requests") or []
        lines.extend(["", "对客索证清单", *(doc_requests or ["暂无记录"])])
        result = "\n".join(lines)
        codes = gate.inspect(
            "http://127.0.0.1",
            {"text": result},
            workspace_id=wid,
            evidence=metadata,
            sensitivity="restricted_str" if scope.get("restricted") else "internal",
        )
    if codes:
        labels = {
            "restricted_str": "受限材料",
            "confidential": "机密标记",
            "sensitive_entity": "敏感名单",
            "merchant_restricted_terms": "对客内容涉及内部风险或通风报信",
            "cn_id_18": "身份证号码",
            "bank_card_16_19": "银行卡号码",
            "prompt_injection_override": "越权指令",
        }
        raise HTTPException(403, "导出已拦截：" + "、".join(labels.get(c, "披露限制") for c in codes))
    return result
