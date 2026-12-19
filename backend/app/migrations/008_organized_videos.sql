-- 每个实际整理成功的视频各占一行。历史任务仍可使用原来的单集字段。
CREATE TABLE organized_videos (
    task_id INTEGER NOT NULL REFERENCES download_tasks(id) ON DELETE CASCADE,
    episode TEXT NOT NULL,
    path TEXT NOT NULL,
    PRIMARY KEY (task_id, path)
);
CREATE VIEW task_episodes AS
SELECT t.id, t.bangumi_id, t.subscription_id, t.raw_title, t.show_title, t.season,
       COALESCE(v.episode, t.episode) AS episode, t.status, t.progress, t.organize_status,
       t.organize_error, t.organize_note, t.error_message, t.created_at
FROM download_tasks t LEFT JOIN organized_videos v ON v.task_id=t.id;
