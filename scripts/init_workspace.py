"""Initialize the private SQLite kernel from the pinned pack, without network or model credentials."""
import os
from pathlib import Path
import sys
from contextlib import closing

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.config import DEFAULT_DATA, validate_data_dir
from backend.app.db import open_db
from backend.app.knowledge import load_pack


ENV_TEMPLATE = """# 模型配置。填写等号右侧，保存为 UTF-8。同名环境变量优先。
# 模型端点：本机 Ollama 示例 http://127.0.0.1:11434/v1
# 外部兼容 API 示例 https://api.example.com/v1，请换成服务商提供的 HTTPS 地址。
FINRISK_ENDPOINT=
# 模型名：本机填写 ollama list 中的模型名，外部 API 填写服务商的模型标识。
FINRISK_MODEL=
# API 密钥：按服务商要求填写，本机无鉴权时留空。
FINRISK_API_KEY=
# 外发拦截词：多个词用英文逗号分隔。留空表示不添加自定义词。
FINRISK_BLACKLIST=
"""


def initialize():
    path = validate_data_dir(os.environ.get("FINRISK_DATA_DIR", DEFAULT_DATA))
    path.mkdir(parents=True, exist_ok=True)
    config = path / ".env.local"
    try:
        with config.open("x", encoding="utf-8") as template:
            template.write(ENV_TEMPLATE)
    except FileExistsError:
        if config.is_symlink() or not config.is_file() or config.resolve().parent != path:
            raise ValueError("配置文件须为私有目录内的普通文件")
    print(f"模型配置文件 {config}")
    with closing(open_db(path / "finrisk.db")) as db:
        load_pack(db)
        rows = db.execute("SELECT count(*) FROM knowledge_items WHERE source_tier='public_core'").fetchone()[0]
        print(f"PASS private workspace {path} | {rows} public records | "
              f"WAL={db.execute('PRAGMA journal_mode').fetchone()[0]} FK={db.execute('PRAGMA foreign_keys').fetchone()[0]}")


if __name__ == "__main__":
    try:
        initialize()
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
