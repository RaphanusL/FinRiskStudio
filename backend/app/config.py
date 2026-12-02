from dataclasses import dataclass, field
import ipaddress
import math
import os
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA = ROOT.parent / "data"


def validate_data_dir(path):
    raw = Path(path).absolute()
    if "workbench" + "2.0" in [part.casefold() for part in raw.parts]:
        raise ValueError("目录超出本项目隔离边界")
    resolved = raw.resolve()
    for candidate in (raw, resolved):
        if candidate == ROOT or ROOT in candidate.parents:
            raise ValueError("私有数据须位于项目之外")
        for parent in (candidate, *candidate.parents):
            if (parent.name.casefold() == ".git" or (parent / ".git").exists()
                    or ((parent / "HEAD").is_file() and (parent / "objects").is_dir())):
                raise ValueError("私有数据目录位于 Git 工作树或 Git 元数据目录内")
    return resolved


def endpoint_type(url):
    loc = urlsplit(url)
    if (not loc.hostname or loc.scheme not in {"http", "https"} or loc.username is not None
            or loc.password is not None or loc.query or loc.fragment or "\\" in url
            or any(ord(c) < 33 for c in url)):
        raise ValueError("模型端点格式不合法")
    _ = loc.port
    try:
        local = ipaddress.ip_address(loc.hostname).is_loopback
    except ValueError:
        local = loc.hostname.lower() == "localhost"
    if not local and loc.scheme != "https":
        raise ValueError("外部模型端点须使用 HTTPS")
    return "local_loopback" if local else "external_remote"


@dataclass(frozen=True)
class Settings:
    endpoint: str
    model: str
    api_key: str = field(default="", repr=False)
    blacklist: tuple[str, ...] = ()
    data_dir: Path = DEFAULT_DATA
    timeout: float = 180.0

    def __post_init__(self):
        validate_data_dir(self.data_dir)
        endpoint_type(self.endpoint)
        if not math.isfinite(self.timeout) or self.timeout <= 0:
            raise ValueError("FINRISK_TIMEOUT 须为正的有限秒数")
        if not self.model.strip():
            raise ValueError("请配置 FINRISK_MODEL")

    @classmethod
    def load(cls):
        data_dir = validate_data_dir(os.environ.get("FINRISK_DATA_DIR", DEFAULT_DATA))
        values = {}
        env_file = data_dir / ".env.local"
        if env_file.is_symlink() or (env_file.exists() and env_file.resolve().parent != data_dir):
            raise ValueError("配置文件须位于私有目录内")
        if env_file.exists():
            for line in env_file.read_text(encoding="utf-8-sig").splitlines():
                if line.strip() and not line.lstrip().startswith("#"):
                    key, sep, value = line.partition("=")
                    if not sep:
                        raise ValueError("私有配置行缺少等号")
                    values[key.strip()] = value.strip().strip("\"'")
        values.update(os.environ)
        return cls(values.get("FINRISK_ENDPOINT", ""), values.get("FINRISK_MODEL", ""),
                   values.get("FINRISK_API_KEY", ""),
                   tuple(x.strip() for x in values.get("FINRISK_BLACKLIST", "").split(",") if x.strip()),
                   data_dir, float(values.get("FINRISK_TIMEOUT", "180")))
