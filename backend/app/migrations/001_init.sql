-- 001：Phase 1 用到的基础表。
-- 追番订阅表 subscriptions 与下载表 download_tasks 留到 Phase 2～3 用新脚本添加。

-- 系统配置（Key-Value），值统一存为文本（复杂值可存 JSON 字符串）
CREATE TABLE settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 外部 API 响应缓存（如 Bangumi 每日放送表、番剧详情），payload 为 JSON 字符串
CREATE TABLE metadata_cache (
    cache_key  TEXT PRIMARY KEY,
    payload    TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
