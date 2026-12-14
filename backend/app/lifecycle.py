"""Read-only business and inbox projections. Ownership and closure stay with the source records."""

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
import json
from typing import Literal, get_args

from fastapi import APIRouter, HTTPException

from .assessments import assessment_summaries
from .governance import one, rows
from .impact import RAIL_KINDS, business_entities, business_paths, control_links, control_scope
from .progressive import DECISION_LABELS
from .proposals import _summarize_package_objects, proposal_corridors


Kind = Literal["pending_proposals", "planned_todos", "regwatch_impacts", "remediation_actions",
               "control_retests_and_expiries"]
PROPOSAL_CLOSURE = {
    "profile_unknown_fill": "通过档案差异复核提交快照，或忽略提议",
    "planned_todo": "转为计划待办或忽略提议，转待办不代表前提已落实",
    "internal_policy": "转为内部口径或忽略提议",
    "active_corridor": "确认业务路径或忽略提议",
}


def _item(kind: Kind, source_type, row, cids, url, condition, today):
    ids = sorted(set(cids) - {None})
    return dict(row, kind=kind, source_type=source_type, source_url=url, close_condition=condition,
                corridor_ids=ids, corridor_id=ids[0] if len(ids) == 1 else None,
                overdue=bool(row.get("due_date") and row["due_date"] < today))


def _controls(db, wid, parties, today):
    links = control_links(db, wid)
    latest = {r["control_id"]: r for r in rows(db, """
        SELECT * FROM (SELECT t.*, row_number() OVER (
            PARTITION BY control_id ORDER BY tested_at DESC,rowid DESC) AS rn
            FROM control_tests t WHERE workspace_id=?) WHERE rn=1""", (wid,))}
    closed = {r[0] for r in db.execute("""
        SELECT coalesce(i.control_id,l.control_id) FROM actions a
        LEFT JOIN assessment_issues i ON i.id=a.issue_id
        LEFT JOIN impact_links l ON l.id=a.impact_link_id OR l.linked_action_id=a.id
        WHERE a.workspace_id=? AND a.status='closed'""", (wid,))}
    controls = rows(db, """
        SELECT c.*,e.status evidence_status FROM controls c LEFT JOIN evidences e ON e.id=c.evidence_id
        WHERE c.workspace_id=? ORDER BY c.rowid""", (wid,))
    for control in controls:
        key = control["id"]
        test = latest.get(key)
        if test:
            test.pop("rn")
        scopes = {}
        for cid, entities in parties.items():
            scope = control_scope(links.get(key), cid, entities)
            if scope:
                scopes[cid] = scope
        conclusion = control["verification_conclusion"]
        deficient = conclusion == "deficient"
        expired = conclusion == "evidence_expired" or control["evidence_status"] in ("expired", "withdrawn")
        due = control["review_due_date"]
        overdue = bool(due and due < today)
        control.update(latest_test=test, deficient=deficient, evidence_expired=expired,
                       review_overdue=overdue, needs_retest=deficient or expired or overdue,
                       remediation_closed=key in closed)
        yield control, scopes


def _proposals_and_plans(db, wid, today):
    for row in rows(db, """
        SELECT p.id,p.session_id,p.source_message_id,p.proposal_route,p.status,p.package_json,
               p.created_at,s.corridor_id FROM fact_proposals p JOIN sessions s ON s.id=p.session_id
        WHERE s.workspace_id=? AND p.status='pending' ORDER BY p.rowid DESC""", (wid,)):
        package = json.loads(row.pop("package_json"))
        cids = proposal_corridors(package, row["corridor_id"])
        row["summary"] = _summarize_package_objects(package["objects"])
        yield _item("pending_proposals", "fact_proposal", row, cids, f"/api/sessions/{row['session_id']}",
                    PROPOSAL_CLOSURE[row["proposal_route"]], today)
    for row in rows(db, """
        SELECT f.id,f.corridor_id,f.state_layer,f.epistemic_status,f.value_json,f.recorded_at,
               CASE WHEN s.id IS NOT NULL THEN p.id END proposal_id,s.id session_id FROM facts f
        LEFT JOIN fact_proposals p ON p.id=json_extract(f.value_json,'$.proposal_id')
        LEFT JOIN sessions s ON s.id=p.session_id AND s.workspace_id=f.workspace_id
        WHERE f.workspace_id=? AND f.field_name='planned_todo' ORDER BY f.rowid DESC""", (wid,)):
        value = json.loads(row.pop("value_json"))
        row["summary"] = (value.get("summary") or "待核计划前提") if isinstance(value, dict) else str(value)
        if isinstance(value, dict):
            row["note"] = value.get("note")
        url = f"/api/sessions/{row['session_id']}" if row["session_id"] else f"/api/workspaces/{wid}/records"
        yield _item("planned_todos", "fact", row, [row["corridor_id"]], url,
                    "核实并登记前提是否落实。计划事实没有独立结项状态，不能按整改结项", today)


def _changes_and_actions(db, wid, today):
    impacts = defaultdict(list)
    linked_actions = defaultdict(set)
    for link in rows(db, """
        SELECT l.*,a.status action_status FROM impact_links l
        JOIN change_events e ON e.id=l.event_id LEFT JOIN actions a ON a.id=l.linked_action_id
        WHERE l.workspace_id=? AND e.status!='closed' ORDER BY l.rowid""", (wid,)):
        impacts[link["event_id"]].append(link)
        if link["linked_action_id"]:
            linked_actions[link["linked_action_id"]].add(link["corridor_id"])
    for event in rows(db, """
        SELECT id,summary,status,change_type,published_on,effective_on,target_corridor_id
        FROM change_events WHERE workspace_id=? AND status!='closed' ORDER BY rowid DESC""", (wid,)):
        event["impacts"] = impacts[event["id"]]
        ids = [link["corridor_id"] for link in event["impacts"]] or [event["target_corridor_id"]]
        yield _item("regwatch_impacts", "change_event", event, ids,
                    f"/api/workspaces/{wid}/change-events/{event['id']}",
                    "核实变更并逐项排查。确认影响须有证据结项或已定稿的暂缓或拒绝决策，再记录关闭原因", today)
    for action in rows(db, """
        SELECT a.*,i.assessment_id,coalesce(i.control_id,l.control_id) control_id,l.event_id,
               coalesce(t.corridor_id,l.corridor_id,f.corridor_id) corridor_id
        FROM actions a LEFT JOIN assessment_issues i ON i.id=a.issue_id
        LEFT JOIN assessments t ON t.id=i.assessment_id LEFT JOIN flows f ON f.id=i.flow_id
        LEFT JOIN impact_links l ON l.id=a.impact_link_id
        WHERE a.workspace_id=? AND a.status IN ('open','in_progress') ORDER BY a.rowid DESC""", (wid,)):
        action["summary"] = action["description"]
        url = (f"/api/assessments/{action['assessment_id']}" if action["assessment_id"] else
               f"/api/workspaces/{wid}/change-events/{action['event_id']}")
        ids = linked_actions[action["id"]] | {action["corridor_id"]}
        yield _item("remediation_actions", "action", action, ids, url,
                    "凭已核验证据和处理说明结项，或说明原因取消。结项不替代控制复测", today)


def _reviews(db, wid, today, paths, parties, controls):
    records = f"/api/workspaces/{wid}/records"
    kind = "control_retests_and_expiries"
    for control, scopes in controls:
        if not control["needs_retest"]:
            continue
        reason = "存在实测缺陷" if control["deficient"] else "证据失效" if control["evidence_expired"] else "复核超期"
        if control["deficient"] and control["remediation_closed"]:
            reason += "，关联整改已有结项，仍须复测"
        item = dict(control, summary=f"{control['name']} · {reason}", due_date=control["review_due_date"])
        yield _item(kind, "control", item, scopes, records, "完成复测，更新实测结论、有效证据和复核日", today)
    for row in rows(db, """
        SELECT id,title summary,entity_id,corridor_id,review_due_date due_date FROM private_knowledge
        WHERE workspace_id=? AND superseded_by_id IS NULL AND review_due_date<? ORDER BY rowid""", (wid, today)):
        ids = [row["corridor_id"]] if row["corridor_id"] else [
            cid for cid, entities in parties.items() if not row["entity_id"] or row["entity_id"] in entities]
        yield _item(kind, "private_knowledge", row, ids, f"/api/workspaces/{wid}/private-knowledge",
                    "复核口径并更新复核日或以新版本替代", today)
    cutoff = (date.fromisoformat(today) + timedelta(days=30)).isoformat()
    for row in rows(db, """
        SELECT id,license_kind summary,entity_id,renewal_due_date,valid_to FROM licenses
        WHERE workspace_id=? AND is_active=1 AND (renewal_due_date<=? OR valid_to<=?) ORDER BY rowid""",
                    (wid, cutoff, cutoff)):
        row["due_date"] = min(v for v in (row["renewal_due_date"], row["valid_to"]) if v)
        ids = [cid for cid, entities in parties.items() if row["entity_id"] in entities]
        yield _item(kind, "license", row, ids, records, "核实续期和有效期，通过档案快照更新", today)
    for row in rows(db, """
        SELECT id,name summary,review_due_date due_date FROM accounts
        WHERE workspace_id=? AND is_active=1 AND review_due_date<=? ORDER BY rowid""", (wid, cutoff)):
        ids = [cid for cid, path in paths.items() if any(f["via_account_id"] == row["id"] for f in path["flows"])]
        yield _item(kind, "account", row, ids, records, "完成通道协议年审，通过档案快照更新复核日", today)


def _for_business(item, cid):
    scoped = dict(item, corridor_id=cid)
    if "impacts" in item:
        scoped["impacts"] = [link for link in item["impacts"] if link["corridor_id"] == cid]
    return scoped


def _workspace(db, wid, cid=None):
    one(db, "SELECT id FROM workspaces WHERE id=?", (wid,))
    paths = business_paths(db, wid)
    if cid is not None and cid not in paths:
        raise HTTPException(404, "业务不存在或不属于该工作区")
    parties = {key: business_entities(path) for key, path in paths.items()}
    today = date.today().isoformat()
    controls = list(_controls(db, wid, parties, today))
    items = [
        *_proposals_and_plans(db, wid, today),
        *_changes_and_actions(db, wid, today),
        *_reviews(db, wid, today, paths, parties, controls),
    ]
    return paths, controls, items


def _counts(items):
    counts = Counter(item["kind"] for item in items)
    return {kind: counts[kind] for kind in get_args(Kind)} | {"total": len(items)}


def _summary(path, sessions, assessments, items, shared, changes):
    latest = max((a for a in assessments if a["status"] == "finalized"),
                 key=lambda a: a["finalized_at"] or a["assessment_date"], default=None)
    stage = "尚无正式评估"
    blockers = []
    if latest:
        verdict = latest["effective_verdict"]
        stage = f"最新定稿：{verdict['label']} · {DECISION_LABELS[latest['decision_status']]}"
        blockers.extend(verdict["prerequisites"])
        if latest["profile_updated_since_finalized"]:
            changes.append("定稿后机构档案已变更，须复核影响")
    if any(a["status"] == "draft" for a in assessments):
        stage += " · 有待定稿草稿"
        for assessment in assessments:
            if assessment["status"] == "draft":
                blockers.extend(assessment["effective_verdict"]["prerequisites"])
    if sessions:
        blockers.extend(f"{item['label']}：{item['content']}" for item in sessions[0]["working_brief"]
                        if item["status"] != "confirmed")
        blockers.extend(sessions[0]["hypothesis_prerequisites"])
    for item in items:
        if item["source_type"] in ("change_event", "control"):
            changes.append(item["summary"])
        if item["kind"] == "planned_todos" and item["summary"]:
            blockers.append(item["summary"])
    rails = [f for f in path["flows"] if f["flow_kind"] in RAIL_KINDS]
    if not rails:
        blockers.append("尚未登记资金路径，上游依赖待核")
    for flow in rails:
        if flow["upstream_gap"] == "missing_via_account":
            blockers.append("经由账户待核")
        elif flow["upstream_gap"]:
            blockers.append(f"{flow['via_account_name']}的上游清算行待核")
        if flow["via_account_active"] == 0:
            blockers.append(f"经由账户{flow['via_account_name']}已停用")
        if flow["upstream_correspondent_entity_id"] in shared:
            blockers.append(f"多条业务共用上游清算行{flow['upstream_correspondent_name']}")
    return {
        "current_stage": stage,
        "recent_changes": list(dict.fromkeys(changes)),
        "evidence_and_owners": {
            "counts": _counts(items),
            "nearest_due_date": min((i["due_date"] for i in items if i.get("due_date")), default=None),
            "owner_roles": sorted({i["owner_role"] for i in items if i.get("owner_role")}),
        },
        "judgment_breakers": list(dict.fromkeys(blockers)),
    }


def _businesses(db, wid, cid=None):
    paths, controls, items = _workspace(db, wid, cid)
    sessions, assessments, pending = defaultdict(list), defaultdict(list), defaultdict(list)
    changes, activity = defaultdict(list), defaultdict(list)
    upstream = defaultdict(set)
    for key, path in paths.items():
        for flow in path["flows"]:
            if flow["flow_kind"] in RAIL_KINDS and flow["upstream_correspondent_entity_id"]:
                upstream[flow["upstream_correspondent_entity_id"]].add(key)
    shared = {eid for eid, ids in upstream.items() if len(ids) > 1}
    session_order = {}
    for session in rows(db, """
        SELECT s.id,s.title,s.corridor_id,s.session_mode,s.created_at,s.working_brief_json,s.rowid seq,
            coalesce(max(m.created_at),s.created_at) last_activity_at,
            (SELECT t.hypothesis_prerequisites_json FROM chat_turns t
             WHERE t.session_id=s.id AND t.state='complete' AND t.turn_mode='review'
               AND json_extract(t.review_json,'$.turn_context.active_business.id')=s.corridor_id
             ORDER BY t.rowid DESC LIMIT 1) prerequisites
        FROM sessions s LEFT JOIN messages m ON m.session_id=s.id
        WHERE s.workspace_id=? AND s.corridor_id IS NOT NULL
        GROUP BY s.id ORDER BY last_activity_at DESC,s.rowid DESC""", (wid,)):
        key = session["corridor_id"]
        seq = session.pop("seq")
        session_order.setdefault(key, (session["last_activity_at"], seq))
        session["working_brief"] = json.loads(session.pop("working_brief_json"))
        session["hypothesis_prerequisites"] = json.loads(session.pop("prerequisites") or "[]")
        sessions[key].append(session)
        activity[key].append(session["last_activity_at"])
    for assessment in assessment_summaries(db, wid):
        key = assessment["corridor_id"]
        assessments[key].append(assessment)
        activity[key].append(assessment["finalized_at"] or assessment["assessment_date"])
    for snap in rows(db, """
        SELECT created_at,display_label,json_extract(diff_json,'$.impact_summary.affected_corridors') affected
        FROM org_profile_snapshots WHERE workspace_id=? ORDER BY revision_no DESC""", (wid,)):
        for affected in json.loads(snap["affected"] or "[]"):
            key = affected["id"]
            if not changes[key]:
                changes[key].append(f"{snap['display_label']} · {affected['reason']}")
                activity[key].append(snap["created_at"])
    for control, scopes in controls:
        if control["latest_test"]:
            for key in scopes:
                activity[key].append(control["latest_test"]["recorded_at"])
    for item in items:
        for key in item["corridor_ids"]:
            pending[key].append(_for_business(item, key))
            activity[key].append(item.get("created_at") or item.get("recorded_at") or item.get("published_on"))
    businesses = []
    for key, path in paths.items():
        if cid is not None and cid != key:
            continue
        last = max((_activity_time(stamp) for stamp in activity[key] if stamp), default=None)
        business = dict(path, last_activity_at=last, four_line_summary=_summary(
            path, sessions[key], assessments[key], pending[key], shared, changes[key]))
        if cid is not None:
            business.update(sessions=sessions[key], assessments=assessments[key], pending_items=pending[key],
                            controls=[dict(control, applicable_scope=scopes[key])
                                      for control, scopes in controls if key in scopes])
            return business
        businesses.append(business)
    # SQLite timestamps have second precision. Break ties with the latest local session.
    businesses.sort(key=lambda b: (b["last_activity_at"] or "", session_order.get(b["id"], ("", 0))), reverse=True)
    return {"items": businesses}


def _activity_time(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc).isoformat(timespec="microseconds")


def register_lifecycle(db):
    api = APIRouter(prefix="/api/workspaces/{wid}")

    @api.get("/businesses")
    async def businesses(wid: str):
        return _businesses(db(), wid)

    @api.get("/businesses/{cid}")
    async def business(wid: str, cid: str):
        return _businesses(db(), wid, cid)

    @api.get("/inbox")
    async def inbox(wid: str, corridor_id: str | None = None, kind: Kind | None = None):
        _, _, items = _workspace(db(), wid, corridor_id)
        if corridor_id is not None:
            items = [_for_business(i, corridor_id) for i in items if corridor_id in i["corridor_ids"]]
        if kind is not None:
            items = [i for i in items if i["kind"] == kind]
        return {"items": items, "counts": _counts(items)}

    return api
