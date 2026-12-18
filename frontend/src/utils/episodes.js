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

// 分数越小越好：先看字幕语言，再看画质，最后看是不是偏好的字幕组
export function versionScore(item, prefs) {
  const parsed = item.parsed || {}
  const order = SUBTITLE_ORDER[prefs.subtitle] || SUBTITLE_ORDER['简体']
  const subIndex = order.indexOf(parsed.subtitle)
  let score = (subIndex === -1 ? order.length : subIndex) * 10
  if (parsed.resolution !== prefs.resolution) {
    const want = RESOLUTION_ORDER.indexOf(prefs.resolution)
    const have = RESOLUTION_ORDER.indexOf(parsed.resolution)
    score += have === -1 ? 4 : 1 + Math.abs(have - want)
  }
  if (prefs.subgroup && parsed.subgroup !== prefs.subgroup) score += 100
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

// 返回 { byEpisode: Map<集数, 版本列表（最好的在前）>, others: 合集和认不出集数的资源, latest: 资源里最新的一集 }
export function groupByEpisode(resources, prefs) {
  const byEpisode = new Map()
  const others = []
  for (const item of resources) {
    const ep = episodeNumber(item)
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

// 字幕组按出现次数排序，偏好栏里只列最常见的几个
export function topSubgroups(resources, count = 5) {
  const counts = new Map()
  for (const item of resources) {
    const group = item.parsed?.subgroup
    if (group) counts.set(group, (counts.get(group) || 0) + 1)
  }
  return [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, count).map(([group]) => group)
}

// 下载任务的状态归成三类：done 已下载 / queued 下载中 / failed 出错
export function taskState(task) {
  if (task.status === 'failed' || task.organize_status === 'failed') return 'failed'
  if (task.status === 'completed' || task.status === 'organized') return 'done'
  return 'queued'
}
