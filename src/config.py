import os
from pathlib import Path
from dotenv import load_dotenv

_env_path = Path(__file__).resolve().parent.parent / ".env"
if _env_path.exists():
    try:
        load_dotenv(_env_path, override=False)
    except UnicodeDecodeError:
        _raw = _env_path.read_bytes()
        _text = _raw.decode("utf-8-sig")
        _env_path.write_text(_text, encoding="utf-8")
        load_dotenv(_env_path, override=False)
    except Exception:
        pass

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")

FEISHU_APP_ID = os.getenv("FEISHU_APP_ID", "")
FEISHU_APP_SECRET = os.getenv("FEISHU_APP_SECRET", "")

# 飞书事件订阅安全配置
# Verification Token：用于签名校验（推荐配置）
FEISHU_VERIFICATION_TOKEN = os.getenv("FEISHU_VERIFICATION_TOKEN", "")
# Encrypt Key：用于请求体 AES 解密（如果飞书开启了加密模式则必须配置）
FEISHU_ENCRYPT_KEY = os.getenv("FEISHU_ENCRYPT_KEY", "")

FEISHU_DOC_PARENT_ID = os.getenv("FEISHU_DOC_PARENT_ID", "")
FEISHU_TABLE_ID = os.getenv("FEISHU_TABLE_ID", "")
FEISHU_TABLE_NAME = os.getenv("FEISHU_TABLE_NAME", "论文库")

MAX_PAPER_CHARS = int(os.getenv("MAX_PAPER_CHARS", "50000"))
API_TIMEOUT = int(os.getenv("API_TIMEOUT", "120"))
MAX_RETRIES = int(os.getenv("MAX_RETRIES", "3"))
