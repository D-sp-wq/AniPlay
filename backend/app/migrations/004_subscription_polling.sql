-- 004：订阅规则与定时轮询所需字段和记录表。
-- 注意：本文件由 database.py 在单个事务中执行，禁止包含 BEGIN / COMMIT 等语句。

-- 搜索关键词：留空时用番名搜索；番名和字幕组发布的标题对不上时可以手动改
ALTER TABLE subscriptions ADD COLUMN search_keyword TEXT NOT NULL DEFAULT '';
-- 集数偏移：有的字幕组给续作用连续编号（第二季第 10 集写成 38），填前作的总集数（28）就能换算回来
ALTER TABLE subscriptions ADD COLUMN episode_offset INTEGER NOT NULL DEFAULT 0;
-- 本季总话数：换算后的集数超过它就不自动下载（0 表示不限制），防止把连续编号当成本季集数
ALTER TABLE subscriptions ADD COLUMN max_episode INTEGER NOT NULL DEFAULT 0;
-- 是否已经做过第一次检查（第一次只下载当前最新一集，旧的集数只记录不下载）
ALTER TABLE subscriptions ADD COLUMN baseline_done INTEGER NOT NULL DEFAULT 0;
-- 最近一次检查的结果：ok / error，以及给人看的说明
ALTER TABLE subscriptions ADD COLUMN last_check_status TEXT;
ALTER TABLE subscriptions ADD COLUMN last_check_message TEXT;

-- 已处理过的资源：即使用户之后把下载任务删掉，也不会被重新下载
CREATE TABLE subscription_seen (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    subscription_id INTEGER NOT NULL REFERENCES subscriptions(id) ON DELETE CASCADE,
    resource_key    TEXT NOT NULL,   -- info_hash，没有时用磁力/种子链接
    episode_key     TEXT,            -- 规范化后的集数（"05v2" 记为 "5"）
    title           TEXT NOT NULL,
    kind            TEXT NOT NULL,   -- downloaded（已推送下载）/ baseline（第一次检查时已存在的旧集）/ failed（下载器拒绝了它，不再重试）
    created_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (subscription_id, resource_key)
);
CREATE INDEX idx_subscription_seen_episode ON subscription_seen (subscription_id, episode_key);
