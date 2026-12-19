-- 旧记录按当时可知的订阅季度归档，切季后保留历史。
ALTER TABLE subscriptions ADD COLUMN start_episode INTEGER;
ALTER TABLE subscriptions ADD COLUMN revision INTEGER NOT NULL DEFAULT 0;
ALTER TABLE subscription_seen ADD COLUMN season INTEGER NOT NULL DEFAULT 1;
UPDATE subscription_seen SET season = COALESCE(
 (SELECT season FROM subscriptions WHERE id = subscription_id), 1);
UPDATE download_tasks SET season = (SELECT season FROM subscriptions WHERE id = subscription_id)
 WHERE season IS NULL AND subscription_id IS NOT NULL;
UPDATE subscriptions SET start_episode = (
 SELECT MIN(CAST(episode_key AS INTEGER)) FROM subscription_seen
 WHERE subscription_id = subscriptions.id AND kind = 'downloaded' AND episode_key IS NOT NULL
) WHERE baseline_done = 1;
