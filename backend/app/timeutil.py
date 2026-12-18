"""时间格式：数据库里的时间是 UTC 且不带时区标记，对外统一成带 Z 的 ISO 格式（如 2026-12-18T08:30:00Z），
这样浏览器能正确换算成本地时间，不会把 UTC 当成本地时间显示。"""

from datetime import datetime, timezone


def iso_utc(value: object) -> str | None:
    if value is None or value == "":
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        return text
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return text  # 认不出的格式原样返回，不丢信息
    return parsed.replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
