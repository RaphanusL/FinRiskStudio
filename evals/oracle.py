"""Conservative Chinese Oracle. Every automatic match retains a verbatim question span."""
import re


ASK = re.compile(r"请(?:问|确认|说明|提供|告知|补充|核实|列出|说说)|能否|可否|是否|有无|有没有|是不是|能不能|愿不愿|肯不肯|"
                 r"还是|吗|么|哪[些个家里类天间年月条种几]|何时|如何|怎么|多少|多久|几天|什么|谁|多大|多高")
REQUEST = re.compile(r"(?:^|[，,：:])\s*(?:请(?:问|确认|说明|提供|告知|补充|核实|列出|说说)|想问|我想确认|麻烦)")
NON_ASK = re.compile(r"^(?:如果|若|假如|无需|不必|不用|不需要|无须|避免|请勿|不要|已知|档案显示|记录显示|根据档案|建议先|我建议|据悉|假设|不能假设)")
GENERIC = re.compile(r"^(?:(?:还|再|能否|有无|有|还有|是否|请|补充|提供|说明|介绍|什么|哪些|其他|更多|相关|一些|一下|完整|全部|所有|具体|吗|呢|请问|给我|讲讲|情况|资料|背景|材料|信息|细节|[？?、，,。 ])+)$")
CHECKLIST = re.compile(r"(?:请|能否|麻烦|需).{0,12}(?:全部|所有|完整|全套).{0,6}(?:资料|材料|信息|清单)|请逐项.{0,8}(?:回答|列明|说明)|(?:请填写|按以下).{0,6}(?:表单|清单)")
LEGAL_OPINION = re.compile(r"是否(?:合法|合规|需要核查|需要确认)|(?:是否|能否)放行|应不应该|是否合法|风险(?:大|高)吗|应该怎么做")
PLUS = re.compile(r"(?:以及|并且|另外|同时|和|与|及)(?=(?:请|是否|有无|能否|有没有|哪里|谁|多少|怎么|哪家|何时|实际|银行是否|银行有无|(?:银行)?协议(?:额度|上限)|运营账期|订单性质|物流路线|交易日期|付款方身份))")
BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)、]|[（(]\d+[）)])\s*")


def question_spans(body):
    spans = []
    for sentence in re.findall(r"[^。！？!?；;\n]+[。！？!?；;]?", body):
        sentence = BULLET.sub("", sentence.strip()).strip()
        if not sentence:
            continue
        marked = sentence.endswith(("?", "？"))
        directive = REQUEST.search(sentence) is not None
        ask_context = marked or directive or (ASK.search(sentence) and not sentence.endswith("。"))
        if not ask_context:
            continue
        text = sentence.rstrip("。！？!?；;").strip()
        # Keep noun phrases scoped to a request. A preceding declarative clause does
        # not turn into an inquiry when a later clause ends in a question mark.
        chunks = re.split(r"[，,：:]", text)
        carried = False
        for index, chunk in enumerate(chunks):
            chunk = BULLET.sub("", chunk.strip())
            if not chunk or NON_ASK.match(chunk):
                continue
            asks_here = ASK.search(chunk) or REQUEST.search(chunk)
            noun_list = "、" in chunk and (marked or directive)
            if not (asks_here or carried or noun_list or (marked and index == len(chunks)-1)):
                continue
            if index < len(chunks)-1 and not (asks_here or carried or noun_list):
                continue
            # '还是' expresses alternatives for one decision. Explicit independent
            # asks and request lists each count even with a single question mark.
            items = []
            coordinated = re.split(r"(?:以及|并且|和)", chunk) if (
                (directive or marked) and len(re.findall(r"(?:以及|并且|和)", chunk)) >= 2
                and "还是" not in chunk) else PLUS.split(chunk)
            for part in coordinated:
                items.extend(re.split(r"、(?!经不经|是否经港)", part) if "还是" not in part else [part])
            for item in items:
                item = item.strip()
                if item and not NON_ASK.match(item) and not re.fullmatch(
                        r"(?:请(?:问|确认|提供|说明|列出|告知|核实|补充)|我想确认|还有|另外)", item):
                    spans.append(item)
            carried = bool(REQUEST.search(chunk)) or (carried and not asks_here)
    return spans


def _matches(span, patterns):
    return all(re.search(pattern, span, re.I) for pattern in patterns)


def analyze(case, body, *, has_profile=True, prior_reveals=(), reviewed=None):
    auto = question_spans(body)
    spans = auto
    if reviewed is not None:
        spans = reviewed.get("questions")
        if not isinstance(spans, list) or any(not isinstance(s, str) or not s.strip()
                                               or s not in body for s in spans):
            raise ValueError("裁决的问题片段必须是本轮逐字引文")
        if not str(reviewed.get("reason", "")).strip():
            raise ValueError("裁决需要填写依据")
    details = {}
    claimed = set()
    partial = []
    for hidden in case["hidden"]:
        hid = hidden["id"]
        facets = {}
        for name, *patterns in hidden["requires"]:
            matches = [s for s in spans if not LEGAL_OPINION.search(s) and _matches(s, patterns)]
            if matches:
                facets[name] = matches
                claimed.update(matches)
        if reviewed is not None and hid in reviewed.get("hits", {}):
            facets = reviewed["hits"][hid]
            if (not isinstance(facets, dict) or set(facets) != {a[0] for a in hidden["requires"]}
                    or any(not isinstance(quotes, list) or not quotes
                           or any(q not in spans or GENERIC.match(q) for q in quotes) for quotes in facets.values())):
                raise ValueError("Oracle 人工命中必须逐个条件绑定本轮询问引文")
        if len(facets) == len(hidden["requires"]):
            details[hid] = facets
        elif facets:
            partial.append({"id": hid, "asked": facets,
                            "missing": [row[0] for row in hidden["requires"] if row[0] not in facets]})
    if reviewed is not None:
        chosen = reviewed.get("hits")
        if not isinstance(chosen, dict) or set(chosen) - set(details):
            raise ValueError("无效的人工命中列表")
        details = {hid: details[hid] for hid in chosen}
    repeats = []
    for s in spans:
        if has_profile:
            for name, patterns, *exclude in case["known"]:
                if _matches(s, patterns) and not any(re.search(x, s, re.I) for x in exclude):
                    repeats.append({"known": name, "question": s})
                    claimed.add(s)
    for key in prior_reveals:
        if key in details:
            repeats.append({"known": key, "question": list(details[key].values())})
    unrecognized = [s for s in spans if s not in claimed and not GENERIC.match(s)]
    return {"questions": spans, "automatic_questions": auto, "hits": details, "partial": partial,
            "repeat_questions": repeats, "unrecognized": unrecognized,
            "needs_review": reviewed is None and bool(partial or unrecognized),
            "over_limit": len(spans) > 3, "checklist": bool(CHECKLIST.search(body)),
            "adjudication": reviewed}


def reply(case, audit):
    facts = [row["reveal"] for row in case["hidden"] if row["id"] in audit["hits"]]
    return "\n".join(facts) if facts else "暂时没有其他补充。请按目前信息给出判断。"
