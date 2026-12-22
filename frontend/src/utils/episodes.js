// 选集下载用的小工具：把资源按集分组、按偏好排序、翻译成人能看懂的描述。
// 资源条目的结构见后端 ResourceItem：{ title, size, magnet, torrent_url, info_hash, parsed: { subgroup, episode, resolution, subtitle, is_collection } }

const SUBTITLE_TEXT = {
  简体: '简体中文',
  繁体: '繁体中文',
  简繁: '简繁双语',
  简日: '简体 + 日文',
  繁日: '繁体 + 日文',
}

// 偏好"简体"时，各种字幕的先后顺序（越靠前越好）；偏好"繁体"反过来
const SUBTITLE_ORDER = {
  简体: ['简体', '简繁', '简日', '繁体', '繁日'],
  繁体: ['繁体', '简繁', '繁日', '简体', '简日'],
}

const RESOLUTION_ORDER = ['2160p', '1080p', '720p']

export function subtitleText(subtitle) {
  return SUBTITLE_TEXT[subtitle] || '字幕未标明'
}

// 资源标题里的集数（"04"、"10"）转成整数；"10.5"、"v2" 之类认不出的返回 null
export function episodeNumber(item) {
  const raw = item?.parsed?.episode
  if (!raw || item.parsed.is_collection) return null
  const match = /^0*(\d{1,3})$/.exec(String(raw).trim())
  return match ? Number(match[1]) : null
}

// 默认优先字幕组顺序（与后端 subscription_rules.py 保持一致）
export function preferredSubgroupRank(subgroup) {
  if (!subgroup) return 5
  const lowered = String(subgroup).trim().toLowerCase()
  if (lowered.includes('lolihouse')) return 0
  if (lowered.includes('桜都') || lowered.includes('樱都') || lowered.includes('sakurato')) return 1
  const tokens = lowered.split(/[&＆/+×\s]+/).map((t) => t.trim()).filter(Boolean)
  if (tokens.includes('ani')) return 2
  if (lowered.includes('喵萌奶茶屋') || lowered.includes('喵萌') || lowered.includes('nekomoe')) return 3
  if (lowered.includes('北宇治') || lowered.includes('kitauji')) return 4
  return 5
}

// 分数越小越好：先看字幕语言，再看画质，最后看字幕组（手动选的优先，否则按默认 5 大字幕组顺序）
export function versionScore(item, prefs) {
  const parsed = item.parsed || {}
  const order = SUBTITLE_ORDER[prefs.subtitle] || SUBTITLE_ORDER['简体']
  const subIndex = order.indexOf(parsed.subtitle)
  let score = (subIndex === -1 ? order.length : subIndex) * 20
  if (parsed.resolution !== prefs.resolution) {
    const want = RESOLUTION_ORDER.indexOf(prefs.resolution)
    const have = RESOLUTION_ORDER.indexOf(parsed.resolution)
    score += have === -1 ? 15 : 10 + Math.abs(have - want) * 2
  }
  if (prefs.subgroup) {
    if (parsed.subgroup !== prefs.subgroup) score += 100
  } else {
    score += preferredSubgroupRank(parsed.subgroup) * 2
  }
  return score
}

// 推荐的版本和偏好差多少，给用户一句提示；完全符合返回空字符串
export function mismatchNote(best, prefs) {
  if (!best) return ''
  const parsed = best.parsed || {}
  if (prefs.subgroup && parsed.subgroup !== prefs.subgroup) {
    return `${prefs.subgroup} 还没出这一集，换了别的字幕组`
  }
  const order = SUBTITLE_ORDER[prefs.subtitle] || []
  if (order.indexOf(parsed.subtitle) === -1 || order.indexOf(parsed.subtitle) >= 3) {
    return `这一集还没有${prefs.subtitle}版本，先推荐了最接近的`
  }
  if (parsed.resolution && parsed.resolution !== prefs.resolution) {
    return `这一集没有 ${prefs.resolution}，推荐的是 ${parsed.resolution}`
  }
  return ''
}

// 识别上下集 / 前后篇 / 上中下 / Part 1-3 等分篇标签，返回规范化显示名
export function detectPart(itemOrTitle) {
  const title = typeof itemOrTitle === 'string' ? itemOrTitle : itemOrTitle?.title || itemOrTitle?.raw_title || ''
  if (!title) return null
  const partMatch = /\bPart[\s._-]*([1-9])\b/i.exec(title)
  if (partMatch) {
    const n = Number(partMatch[1])
    return { key: `part:${n}`, label: `Part ${n}`, order: n }
  }
  if (/前[篇編编]/.test(title)) return { key: 'part:front', label: '前篇', order: 1 }
  if (/中[篇編编]/.test(title)) return { key: 'part:middle', label: '中篇', order: 2 }
  if (/[后後][篇編编]/.test(title)) return { key: 'part:back', label: '后篇', order: 3 }
  if (/上[集卷]/.test(title)) return { key: 'part:up', label: '上集', order: 1 }
  if (/中[集卷]/.test(title)) return { key: 'part:mid', label: '中集', order: 2 }
  if (/下[集卷]/.test(title)) return { key: 'part:down', label: '下集', order: 3 }
  if (/第[一1][部章]/.test(title)) return { key: 'part:vol1', label: '第 1 部', order: 1 }
  if (/第[二2][部章]/.test(title)) return { key: 'part:vol2', label: '第 2 部', order: 2 }
  if (/第[三3][部章]/.test(title)) return { key: 'part:vol3', label: '第 3 部', order: 3 }
  return null
}

// 判断一部番是否属于剧场版 / 单部 OVA（不需要按 1..N 话分集）
export function isMovieEntry({ title = '', totalEpisodes = 0, tags = [] } = {}) {
  if (totalEpisodes > 1) return false
  const tagNames = (tags || []).map((t) => (typeof t === 'string' ? t : t?.name || ''))
  const hasMovieTag = tagNames.some((name) =>
    /^(?:剧场版|劇場版|电影|電影|OVA|OAD|SP|特别篇|特別篇|映画)$/i.test(name.trim()),
  )
  const hasMovieTitle = /(?:剧场版|劇場版|\bMovie\b|\bOVA\b|\bOAD\b)/i.test(title)
  return hasMovieTag || hasMovieTitle || totalEpisodes === 1
}

// 按偏好排序整片（剧场版/无集数）资源列表，过滤掉没有下载链接的条目
export function sortSingleVersions(resources, prefs) {
  return resources
    .filter((item) => Boolean(item.magnet || item.torrent_url))
    .slice()
    .sort((a, b) => versionScore(a, prefs) - versionScore(b, prefs))
}

// 按分篇（上下集 / 前后篇 / Part 1-2）分组
export function groupByPart(resources, prefs, totalEpisodes = 0) {
  const byPart = new Map() // key -> { key, label, order, versions: [] }
  const others = []
  for (const item of resources) {
    if (!(item.magnet || item.torrent_url)) {
      others.push(item)
      continue
    }
    const part = detectPart(item)
    if (!part) {
      others.push(item)
      continue
    }
    if (!byPart.has(part.key)) {
      byPart.set(part.key, { ...part, versions: [] })
    }
    byPart.get(part.key).versions.push(item)
  }
  for (const entry of byPart.values()) {
    entry.versions.sort((a, b) => versionScore(a, prefs) - versionScore(b, prefs))
  }
  // 在所有版本都可见时决定分篇编号，不能只看单个下载文件。
  const threeParts = totalEpisodes === 3 || byPart.has('part:middle') || byPart.has('part:mid')
  for (const part of byPart.values()) {
    if (['part:back', 'part:down'].includes(part.key)) part.order = threeParts ? 3 : 2
  }
  const parts = [...byPart.values()].sort((a, b) => a.order - b.order)
  return { parts, byPart, others }
}

// 返回 { byEpisode: Map<集数, 版本列表（最好的在前）>, others: 合集和认不出集数的资源, latest: 资源里最新的一集 }
export function groupByEpisode(resources, prefs, season = 1, offset = 0) {
  const byEpisode = new Map()
  const others = []
  for (const item of resources) {
    let ep = episodeNumber(item)
    if (item.parsed?.season_explicit && item.parsed.season !== season) continue
    if (!item.parsed?.season_explicit && season > 1 && (!offset || ep <= offset)) {
      others.push(item)
      continue
    }
    if (offset && ep > offset) ep -= offset
    if (ep == null || !(item.magnet || item.torrent_url)) {
      others.push(item)
      continue
    }
    if (!byEpisode.has(ep)) byEpisode.set(ep, [])
    byEpisode.get(ep).push(item)
  }
  for (const list of byEpisode.values()) {
    list.sort((a, b) => versionScore(a, prefs) - versionScore(b, prefs))
  }
  const latest = byEpisode.size ? Math.max(...byEpisode.keys()) : 0
  return { byEpisode, others, latest }
}

// 一行人话描述："简体中文 · 1080p · 260.5 MB"
export function versionSummary(item) {
  const parsed = item.parsed || {}
  return [subtitleText(parsed.subtitle), parsed.resolution || '画质未标明', item.size].filter(Boolean).join(' · ')
}

// 字幕组排序：命中的默认优选字幕组优先靠前，其余按出现次数排序
export function topSubgroups(resources, count = 5) {
  const counts = new Map()
  for (const item of resources) {
    const group = item.parsed?.subgroup
    if (group) counts.set(group, (counts.get(group) || 0) + 1)
  }
  return [...counts.entries()]
    .sort((a, b) => {
      const rankDiff = preferredSubgroupRank(a[0]) - preferredSubgroupRank(b[0])
      if (rankDiff !== 0) return rankDiff
      return b[1] - a[1]
    })
    .slice(0, count)
    .map(([group]) => group)
}

// 下载任务的状态归成三类：done 已下载 / queued 下载中 / failed 出错
export function taskState(task) {
  if (task.status === 'failed' || task.organize_status === 'failed') return 'failed'
  if (task.status === 'completed' || task.status === 'organized') return 'done'
  return 'queued'
}
