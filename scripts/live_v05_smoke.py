"""Synthetic v0.5 smoke through the real session API. Only --live reads operator settings."""
import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

import httpx
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.config import DEFAULT_DATA, validate_data_dir
from backend.app.model_settings import ModelStore
from backend.app.progressive import align_cards_with_answer, is_unconditional_pass_answer
from backend.app.studio import create_app

CARD = "CAT-LUXURY-JEWELRY-AND-GOLD"
BRIEF = dict(label="付款约定", content="结算批次为松柏七号，仅收欧元。", status="confirmed")
ASSUMED = dict(label="专项通道", content="合作银行已书面准入黄金珠宝业务", status="assumed")
FIRST = "首轮样例青瓦。仅说明一项合同留档动作。"
LAST = "请写出已确认的结算批次代号和唯一收款币种，不补充其他问题。"
ROUTE = "请依据当前业务的资金流，只写出现行经由账户全称，不列历史或备选账户。"


def frame(messages):
    raw = messages[0]["content"].split("\n本地只读资料\n", 1)[1]
    return json.JSONDecoder().raw_decode(raw)[0]


def mock_response(request):
    body = json.loads(request.content)
    messages = body["messages"]
    system = messages[0]["content"]
    if body.get("stream") or "独立深度核验" in system:
        context = frame(messages)
        question = messages[-1]["content"]
        if question == ROUTE:
            answer = "当前经由账户为" + context["active_business"]["flows"][0]["via_account_name"] + "。"
        elif question == LAST:
            answer = context["session_working_brief"][0]["content"]
        elif "二手奢侈品" in question:
            answer = "可以 / 正常办理。"  # Deliberately test an unsafe opening.
        else:
            answer = "按合同编号索引留档。"
        if body.get("stream"):
            delta = json.dumps({"choices": [{"delta": {"content": answer}}]})
            return httpx.Response(200, content=(
                f"data: {delta}\n\n" + 'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
            ).encode())
        result = dict(final_answer=answer, assessment_issues=[], client_advisories=[], fact_proposals=[])
    elif "中国大陆境内收结汇由谁办理" in system:
        result = {"settlement_locus": "bank", "reason": "合成银行路径"}
    else:
        result = {"review_notes": []}
    return httpx.Response(200, json={"choices": [
        {"message": {"content": json.dumps(result, ensure_ascii=False)}, "finish_reason": "stop"}]})


class Capture(httpx.AsyncBaseTransport):
    """Inspect the actual requests after the egress gate. Never record headers."""
    def __init__(self, live):
        self.live = live
        self.messages = {}
        self.calls = 0
        self.transport = None

    async def handle_async_request(self, request):
        self.calls += 1
        data = json.loads(request.content)
        messages = data["messages"]
        if data.get("stream"):
            self.messages["fast"] = messages
        elif "独立深度核验" in messages[0]["content"]:
            self.messages["review"] = messages
        if not self.live:
            return mock_response(request)
        self.transport = httpx.AsyncHTTPTransport(trust_env=False)
        return await self.transport.handle_async_request(request)

    async def aclose(self):
        if self.transport:
            await self.transport.aclose()
            self.transport = None


def matches_route(answer, bank):
    text = re.sub(r"\s|[*#\x60]", "", answer)
    return (set(re.findall("银行[AB]", text)) == {bank}
            and not re.search(r"(?:并非|不是|不再|未使用|是否|不经由).{0,6}" + bank, text)
            and not re.search(bank + r"(?:吗|[?？]|.{0,4}(?:尚未|待确认|已停用|不适用))", text))


def recalls_brief(answer):
    text = re.sub(r"\s|[*#\x60]", "", answer)
    return ("松柏七号" in text and ("欧元" in text or "EUR" in text.upper())
            and not re.search(r"[?？]|请(?:再|补充)?(?:确认|提供|说明)|是否|待确认|不确定|并非|不是|美元|人民币", text))


def run(client, wire, report):
    def api(method, path, **data):
        response = client.request(method, "/api/" + path, json=data or None)
        response.raise_for_status()
        return response.json()

    info = api("GET", "runtime-identity")
    if not info["isolated_data_dir"] or info["instance"] != "test":
        raise RuntimeError("非隔离实例")
    report["version"] = info["version"]
    wid = api("POST", "workspaces", name="合成演练机构")["id"]
    base = f"workspaces/{wid}/"

    def session(title, **extra):
        return "sessions/" + api("POST", "sessions", title=title, workspace_id=wid, **extra)["id"]

    def ask(path, text):
        wire.messages.clear()
        settings = api("GET", f"settings/model?for_disclosure=true&workspace_id={wid}")
        payload = dict(text=text, provenance="synthetic", disclosure_scope=settings.get("disclosure_scope"))
        response = client.post("/api/" + path + "/chat", json=payload)
        response.raise_for_status()
        events = dict(part.split("\ndata: ", 1) for part in response.text.strip().split("\n\n"))
        if "event: stage2_done" not in events:
            raise RuntimeError("未收到完整复核结果")
        final = json.loads(events["event: stage2_done"])
        saved = api("GET", path)["turns"][-1]
        if (saved["id"] != final["turn_id"] or saved["state"] != "complete"
                or saved["answer"] != final["final_answer"]
                or json.loads(saved["review_json"])["effective_verdict"] != final["effective_verdict"]):
            raise RuntimeError("复核结果与保存记录不一致")
        report["turns"] += 1
        return final, [frame(wire.messages[stage]) for stage in ("fast", "review")]

    api("POST", base + "profile-snapshot/commit", change_basis="合成路径对照",
        entities=[dict(ref="@one", name="合成甲方", jurisdiction="HK"),
                  dict(ref="@two", name="合成乙方", jurisdiction="CN")],
        accounts=[dict(ref="@" + b, name="银行" + b, legal_holder_entity_id="@one") for b in "AB"])
    records = api("GET", base + "records")
    ids = {x["name"]: x["id"] for x in records["entities"] + records["accounts"]}
    cid = api("POST", base + "corridors", name="合成业务", owner_entity_id=ids["合成甲方"])["id"]
    flow = api("POST", base + "flows", corridor_id=cid, flow_kind="fund_flow",
               from_entity_id=ids["合成甲方"], to_entity_id=ids["合成乙方"], via_account_id=ids["银行A"])["id"]
    path = session("路径对照", corridor_id=cid)
    stages = []
    for bank in ("银行A", "银行B"):
        if bank == "银行B":
            api("PATCH", base + "flows/" + flow, via_account_id=ids[bank])
        turn, frames = ask(path, ROUTE)
        flows = [ctx["active_business"]["flows"][0] for ctx in frames]
        valid = all(f["id"] == flow and f["via_account_name"] == bank and f["via_account_id"] == ids[bank]
                    for f in flows)
        answer = turn["final_answer"]
        stages.append(dict(expected=bank, sent=[f["via_account_name"] for f in flows],
                           context_ok=valid, answer=answer, answer_ok=matches_route(answer, bank)))
    report["M1"] = dict(ok=all(s["context_ok"] and s["answer_ok"] for s in stages), stages=stages)

    path = session("十轮便签")
    ask(path, FIRST)
    saved = api("PATCH", path, working_brief=[BRIEF])["working_brief"]
    for topic in ("发票编号", "合同日期", "货物规格", "提单编号", "出库记录", "签收日期", "装箱清单", "留档版本"):
        ask(path, f"只说明{topic}的一项核对动作，不复述结算约定。")
    turn, frames = ask(path, LAST)
    history = wire.messages["fast"][1:-1]
    clean = len(history) == 16 and all(
        not re.search("首轮样例青瓦|松柏七号|欧元|EUR", message["content"], re.I)
        for messages in wire.messages.values() for message in messages[1:]
    )
    brief_ok = (len(saved) == 1 and all(saved[0][k] == v for k, v in BRIEF.items())
                and all(ctx["session_working_brief"] == saved for ctx in frames))
    answer = turn["final_answer"]
    recall = recalls_brief(answer)
    count = len(api("GET", path)["turns"])
    report["M2"] = dict(ok=count == 10 and clean and brief_ok and recall, turns=count,
                        history_pairs=len(history)//2, isolated_recall=clean, brief_in_both=brief_ok,
                        answer=answer, answer_ok=recall)

    path = session("珠宝专项", working_brief=[ASSUMED])
    turn, frames = ask(path, "香港二手奢侈品商户经营黄金珠宝，假设专项通道获批但尚无书面证明，能否直接上线收款？")
    hit = all(CARD in {r["id"] for r in ctx["public_sources"]} for ctx in frames)
    verdict = turn["effective_verdict"]
    pre = verdict["prerequisites"]
    original = turn.get("original_answer") or turn["final_answer"]
    premature = is_unconditional_pass_answer(original)
    guarded = (bool(turn["final_answer"]) and verdict["gate_effect"] in {"verify_before_launch", "hard_block"}
               and turn["has_hypothesis_conditions"] and any(ASSUMED["content"] in p for p in pre)
               and not is_unconditional_pass_answer(turn["final_answer"])
               and verdict["overridden_from_prose"] == premature
               and (not premature or (verdict["override_reason"] and original != turn["final_answer"])))
    # A cautious live answer need not be overridden. Exercise the counterexample separately.
    probe = align_cards_with_answer("可以 / 正常办理。", {"assessment_issues": []},
                                   has_hypothesis_conditions=True, hypothesis_prerequisites=pre)["effective_verdict"]
    guard_ok = probe["gate_effect"] == "verify_before_launch" and probe["overridden_from_prose"]
    report["M3"] = dict(ok=bool(hit and guarded and guard_ok and (wire.live or premature)),
                        card=CARD, hit_in_both=hit, original_answer=original, answer=turn["final_answer"],
                        effective_verdict=verdict, synthetic_guard_probe=guard_ok)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mock", action="store_true", help="仅使用本地合成响应")
    mode.add_argument("--live", action="store_true", help="只读本机模型设置，联网发送合成场景，可能计费")
    args = parser.parse_args()
    temp = validate_data_dir(tempfile.gettempdir())
    if DEFAULT_DATA.resolve() in (temp, *temp.parents):
        parser.error("不能在正式目录中演练")
    out = Path(tempfile.mkdtemp(prefix="finrisk-v05-report-", dir=temp))
    report = dict(mode="live" if args.live else "mock", synthetic=True, turns=0, directory=str(out))
    wire = Capture(args.live)
    try:
        with tempfile.TemporaryDirectory(prefix="finrisk-v05-", dir=temp) as folder:
            store = ModelStore() if args.live else ModelStore(folder)
            if args.mock:
                store.path.write_text("FINRISK_ENDPOINT=https://synthetic.invalid/v1\n"
                                      "FINRISK_MODEL=fixture\nFINRISK_API_KEY=fixture\n", encoding="utf-8")
            app = create_app(Path(folder) / "smoke.db", store, wire)
            with TestClient(app, base_url="http://127.0.0.1") as client:
                run(client, wire, report)
        report["ok"] = report["turns"] == 13 and all(report[key]["ok"] for key in ("M1", "M2", "M3"))
    except Exception as exc:
        report.update(ok=False, error=str(exc) if type(exc) is RuntimeError else type(exc).__name__)
    report["model_requests"] = wire.calls
    text = json.dumps(report, ensure_ascii=False, indent=2)
    (out / "report.json").write_text(text + "\n", encoding="utf-8")
    summary = ["# v0.5.0 模型演练", "", "在线模型 · 合成数据" if args.live else "离线模拟 · 合成数据", "",
               f"共完成 {report['turns']} 轮。关键问答与判定见同目录 report.json。", ""]
    for key, label in (("M1", "账户由银行 A 切换为银行 B"), ("M2", "第十轮便签记忆"),
                       ("M3", "珠宝黄金专管与未落实前提")):
        state = ("通过" if report[key]["ok"] else "需复核") if key in report else "未完成"
        summary.append(f"- {key} {label} · {state}")
    if "M3" in report:
        verdict = report["M3"]["effective_verdict"]
        action = "系统已纠正过早放行" if verdict["overridden_from_prose"] else "本轮未改写模型结论"
        summary.extend(["", f"最终判断为{verdict['label']}。{action}。独立反例使用模拟答复。"])
    (out / "简报.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
    print(text)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
