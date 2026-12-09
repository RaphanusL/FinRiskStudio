"""Private credential store. Only public_status crosses the HTTP boundary."""

import os
from pathlib import Path
import re
import tempfile

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from .config import DEFAULT_DATA, Settings, endpoint_type

_CHAT_COMPLETIONS_SUFFIX = re.compile(r"(?i)(?:/chat/completions)+$")


def normalize_endpoint(url: str) -> str:
    cleaned = (url or "").strip().rstrip("/")
    while cleaned and _CHAT_COMPLETIONS_SUFFIX.search(cleaned):
        cleaned = _CHAT_COMPLETIONS_SUFFIX.sub("", cleaned).rstrip("/")
    return cleaned


class ModelInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    endpoint: str = Field(min_length=1, max_length=2048)
    model: str = Field(min_length=1, max_length=256)
    api_key: SecretStr | None = None

    @field_validator("endpoint", mode="before")
    @classmethod
    def _clean_endpoint(cls, value):
        if isinstance(value, str):
            return normalize_endpoint(value)
        return value


class ModelStore:
    def __init__(self, directory=DEFAULT_DATA):
        self.path = Path(directory) / ".env.local"

    def lines(self):
        if self.path.is_symlink() or self.path.resolve() != self.path.absolute():
            raise ValueError("私有配置路径无效")
        return (
            self.path.read_text(encoding="utf-8-sig").splitlines()
            if self.path.exists()
            else []
        )

    def values(self):
        return {
            k.strip(): v.strip().strip("\"'")
            for line in self.lines()
            if not line.lstrip().startswith("#") and "=" in line
            for k, v in [line.split("=", 1)]
        }

    def settings(self, form=None):
        values = self.values()
        old = normalize_endpoint(values.get("FINRISK_ENDPOINT", ""))
        endpoint = normalize_endpoint(form.endpoint) if form else old
        kind = endpoint_type(endpoint)
        key = values.get("FINRISK_API_KEY", "") if endpoint == old else ""
        if form and form.api_key and form.api_key.get_secret_value():
            key = form.api_key.get_secret_value()
        model = form.model if form else values.get("FINRISK_MODEL", "")
        if any(c in key + model for c in "\r\n\x00") or (
            kind == "external_remote" and not key
        ):
            raise ValueError("模型配置不完整")
        return Settings(
            endpoint,
            model,
            key,
            tuple(
                w.strip()
                for w in values.get("FINRISK_BLACKLIST", "").split(",")
                if w.strip()
            ),
            self.path.parent,
            float(values.get("FINRISK_TIMEOUT", "180")),
        )

    def status(self):
        try:
            config = self.settings()
        except ValueError:
            return dict(
                configured=False,
                mode=None,
                endpoint="",
                model="",
                endpoint_type=None,
                masked_key="",
            )
        kind = endpoint_type(config.endpoint)
        return dict(
            configured=True,
            mode="ollama" if kind == "local_loopback" else "external",
            endpoint=config.endpoint,
            model=config.model,
            endpoint_type=kind,
            masked_key="••••••••" if config.api_key else "",
            revision=self.revision(),
        )

    def revision(self):
        return str(self.path.stat().st_mtime_ns)

    def save(self, config):
        updates = dict(
            FINRISK_ENDPOINT=config.endpoint,
            FINRISK_MODEL=config.model,
            FINRISK_API_KEY=config.api_key,
        )
        lines = [
            line
            for line in self.lines()
            if line.partition("=")[0].strip() not in updates
        ]
        lines.extend(k + "=" + v for k, v in updates.items())
        fd, name = tempfile.mkstemp(dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf8") as tmp:
                tmp.write("\n".join(lines) + "\n")
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(name, self.path)
        finally:
            Path(name).unlink(missing_ok=True)
