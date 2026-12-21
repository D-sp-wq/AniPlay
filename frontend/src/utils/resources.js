// 资源检索结果的合并：详情页把 Mikan 和动漫花园分开查（谁先回来先显示谁），这里把两边的结果合到一起。
export const SOURCE_LABELS = { mikan: 'Mikan', dmhy: '动漫花园' }

// Mikan 和动漫花园经常收录同一个种子：按 info_hash 只留第一条，
// 并用重复的那条补上第一条缺的磁力链接、种子地址或大小（和后端的合并规则一样）。
export function mergeResourceLists(lists) {
  const kept = new Map()
  const result = []
  for (const list of lists) {
    for (const item of list || []) {
      const first = item.info_hash ? kept.get(item.info_hash) : null
      if (!first) {
        const copy = { ...item }
        if (item.info_hash) kept.set(item.info_hash, copy)
        result.push(copy)
        continue
      }
      for (const field of ['magnet', 'torrent_url', 'size']) {
        if (!first[field] && item[field]) first[field] = item[field]
      }
    }
  }
  return result
}
