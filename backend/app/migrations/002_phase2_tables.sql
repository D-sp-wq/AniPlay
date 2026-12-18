-- 002：Phase 2 核心表（追番订阅表、下载记录与去重表）。
-- 注意：本文件由 database.py 在单个事务中执行，禁止包含 BEGIN / COMMIT 等语句。

-- 追番订阅表
CREATE TABLE subscriptions (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    bangumi_id        INTEGER NOT NULL UNIQUE,
    title             TEXT NOT NULL,
    poster_url        TEXT,
    source            TEXT NOT NULL DEFAULT 'mikan',
    rss_url           TEXT NOT NULL DEFAULT '',
    subgroup_filter   TEXT NOT NULL DEFAULT '',
    resolution_filter TEXT NOT NULL DEFAULT '',
    include_keywords  TEXT NOT NULL DEFAULT '',
    exclude_keywords  TEXT NOT NULL DEFAULT '',
    save_dir          TEXT NOT NULL DEFAULT '',
    season            INTEGER NOT NULL DEFAULT 1,
    enabled           INTEGER NOT NULL DEFAULT 1,
    last_checked_at   TEXT,
    created_at        TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 下载记录与去重表（info_hash 唯一约束用于防止同一资源重复推送）
CREATE TABLE download_tasks (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    subscription_id   INTEGER REFERENCES subscriptions(id) ON DELETE SET NULL,
    bangumi_id        INTEGER,
    raw_title         TEXT NOT NULL,
    episode           TEXT,
    magnet_or_torrent TEXT NOT NULL,
    info_hash         TEXT UNIQUE,
    downloader        TEXT NOT NULL DEFAULT 'qbittorrent',
    external_gid      TEXT,
    status            TEXT NOT NULL DEFAULT 'pending',
    progress          REAL NOT NULL DEFAULT 0.0,
    size_bytes        INTEGER NOT NULL DEFAULT 0,
    file_path         TEXT,
    error_message     TEXT,
    created_at        TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at        TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
