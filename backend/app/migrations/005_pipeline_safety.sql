-- 005：下载整理的安全网。
-- 注意：本文件由 database.py 在单个事务中执行，禁止包含 BEGIN / COMMIT 等语句。

-- 删除种子之前先把“要移动哪些文件”记下来（JSON）。整理中途崩溃后，据此接着做完，而不是永远卡住
ALTER TABLE download_tasks ADD COLUMN organize_plan TEXT;
-- 整理结果的补充说明：被跳过的文件、Jellyfin 通知失败等（纯文本，多行）
ALTER TABLE download_tasks ADD COLUMN organize_note TEXT;
