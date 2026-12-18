-- 003：自动整理（下载完成后改名并移动到媒体库）所需字段。
-- 注意：本文件由 database.py 在单个事务中执行，禁止包含 BEGIN / COMMIT 等语句。

-- 整理时用的番名与季度（来自详情页或订阅；为空时从资源标题解析）
ALTER TABLE download_tasks ADD COLUMN show_title TEXT;
ALTER TABLE download_tasks ADD COLUMN season INTEGER;

-- 整理状态：pending（等待）/ done（已整理）/ failed（失败，原文件保留，可手动重试）
ALTER TABLE download_tasks ADD COLUMN organize_status TEXT NOT NULL DEFAULT 'pending';
ALTER TABLE download_tasks ADD COLUMN organize_error TEXT;
-- 整理后所在的目录（例如 /media/Anime/某番/Season 01）
ALTER TABLE download_tasks ADD COLUMN organized_path TEXT;
