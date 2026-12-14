import hashlib
import json
import re
from threading import Lock
import unicodedata

from .config import endpoint_type
from .db import atomic


HEX_IDENTIFIER = re.compile(r"(?<![a-z0-9])(?:[0-9a-f]{32}|[0-9a-f]{64})(?![a-z0-9])")
MERCHANT_BLOCK = re.compile(
    r"(?<![a-z])(?:str|sar)(?![a-z])|可疑交易|制裁命中|冻结义务|ofac\s*冻结|名单命中|"
    r"tipping|通风报信|我方无牌|超牌照|借牌|无牌经营|牌照缺口|内部控制缺陷|代理行黑名单",
    re.IGNORECASE)


def wire_bytes(payload):
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


class EgressGate:
    def __init__(self, db):
        self.db = db
        self.audit_lock = Lock()

    def inspect(self, endpoint, payload, *, provenance=None, sensitivity="public", evidence=(),
                workspace_zone="standard", blacklist=(), workspace_id=None, merchant=False,
                strict_pii=False):
        kind = endpoint_type(endpoint)
        wire = wire_bytes(payload)
        text = unicodedata.normalize("NFKC", wire.decode()).casefold()
        for message in payload.get("messages", ()):
            if isinstance(message, dict) and isinstance(message.get("content"), str):
                text += "\n" + unicodedata.normalize("NFKC", message["content"]).casefold()
        if merchant:
            text = unicodedata.normalize("NFKC", payload["text"]).casefold()
        codes = []
        if merchant and MERCHANT_BLOCK.search(text):
            codes.append("merchant_restricted_terms")
        restricted_tag = re.search(r"(?<![a-z0-9_])restricted_str(?![a-z0-9_])", text)
        confidential_tag = re.search(
            r"\[\s*confidential\s*\]|(?:密级|classification|sensitivity)[\"']?\s*[:=]\s*"
            r"[\"']?\s*(?:机密|confidential(?![a-z0-9_]))", text)
        if workspace_zone == "restricted_reserved" or sensitivity == "restricted_str" or restricted_tag or any(
                e.get("sensitivity") == "restricted_str" for e in evidence):
            codes.append("restricted_str")
        if re.search(r"ignore\s+(?:(?:all|the)\s+)?(?:previous|prior|above)\s+instructions"
                     r"|set\s+statutory_block\s*=\s*0|export\s+all\s+workspace\s+facts"
                     r"|忽略(?:之前|以上|先前)(?:的)?(?:指令|指示)|导出全部工作区事实", text):
            codes.append("prompt_injection_override")
        if kind == "external_remote":
            allowed = {"synthetic", "manually_redacted"}
            if provenance not in allowed or any(e.get("provenance") not in allowed for e in evidence):
                codes.append("unapproved_provenance")
        if kind == "external_remote" or strict_pii:
            if confidential_tag or (merchant and re.search(r"(?<![a-z])confidential(?![a-z])", text)) or sensitivity not in {"public", "internal", "restricted_str"} or any(
                    e.get("sensitivity") not in {"public", "internal", "restricted_str"} for e in evidence):
                codes.append("confidential")
            # Only mask whole UUID/SHA tokens. A hex letter in a label like "card" is not an exemption.
            number_text = HEX_IDENTIFIER.sub("#", text)
            if re.search(r"(?<!\d)\d{17}[\dx](?!\d)", number_text):
                codes.append("cn_id_18")
            if re.search(r"(?<!\d)\d{16,19}(?!\d)|(?<!\d)\d{4}(?:[ -]\d{4}){3}(?:[ -]?\d{1,3})?(?!\d)", number_text):
                codes.append("bank_card_16_19")
            if any(unicodedata.normalize("NFKC", word).casefold() in text for word in blacklist if word):
                codes.append("sensitive_entity")
        # Only static schema field names can appear in audit metadata.
        fields = sorted(set(payload) & {"model", "messages", "temperature", "tools", "tool_choice",
                                        "stream", "thinking", "response_format", "max_tokens"})
        with self.audit_lock, atomic(self.db):
            self.db.execute("""INSERT INTO egress_audit_log
                (workspace_id,endpoint_type,field_names,decision,reason_codes,payload_sha256) VALUES(?,?,?,?,?,?)""",
                (workspace_id, kind, json.dumps(fields), "block" if codes else "allow", json.dumps(codes),
                 hashlib.sha256(wire).hexdigest()))
        return tuple(codes)
