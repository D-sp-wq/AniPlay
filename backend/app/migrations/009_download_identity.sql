-- 同哈希重新添加后添加时间会改变。没有观察到原任务时不允许代删文件。
ALTER TABLE download_tasks ADD COLUMN qb_added_on INTEGER;
ALTER TABLE download_tasks ADD COLUMN missing_count INTEGER NOT NULL DEFAULT 0;
