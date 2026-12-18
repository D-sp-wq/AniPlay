-- 006：活动记录。把“后台悄悄做了什么”留下来，让界面能告诉用户发生了什么。
-- 注意：本文件由 database.py 在单个事务中执行，禁止包含 BEGIN / COMMIT 等语句。
CREATE TABLE events (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    level           TEXT NOT NULL DEFAULT 'info',   -- info / warn / error
    kind            TEXT NOT NULL,                  -- download / organize / poll / system
    message         TEXT NOT NULL,
    bangumi_id      INTEGER,
    subscription_id INTEGER,
    task_id         INTEGER
);
CREATE INDEX idx_events_created ON events (id DESC);
