import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { ref, computed, watch } from 'vue'
import { SOURCE_LABELS, mergeResourceLists } from '../src/utils/resources.js'

// 用受控的 API 响应运行组件的 setup 逻辑，不向外部服务器发送请求。
function setup(path, start, end, mocks, exports) {
  const source = readFileSync(new URL('../src/' + path, import.meta.url), 'utf8')
  // 详情页用到的常量和工具；网页内的短时缓存在测试里关掉，每次都走受控的 API 响应
  const helpers = {
    SOURCE_LABELS, mergeResourceLists, RESOURCE_MEMO_MS: 0, RESOURCE_SOURCES: ['mikan', 'dmhy'], PER_SOURCE_LIMIT: 50,
    peek: () => null, remember: (key, value) => value, isOlderThan: () => true,
  }
  const scope = { ref, computed, watch, ...helpers, ...mocks }
  const body = source.slice(source.indexOf(start), source.indexOf(end))
  return Function(...Object.keys(scope), body + ';return {' + exports + '}')(...Object.values(scope))
}

test('17 changing subject never deletes the previous subscription', async () => {
  const actions = []
  let resolve
  const pending = new Promise(r => { resolve = r })
  let count = 0
  const page = setup('views/AnimeDetailView.vue', 'const detail =', 'watch(', {
    window: {history:{}}, getAnimeDetail: async id => ({id,title:'Show'}),
    getSubscriptions: () => ++count === 1 ? [{id:100,bangumi_id:1}] : pending,
    searchResources: async () => ({items:[]}), deleteSubscription: id => actions.push(id),
    createSubscription: data => { actions.push(data.bangumi_id); return {id:101} },
    checkSubscription: async () => ({message:'ok'}),
  }, 'loadDetail,toggleSubscription')
  await page.loadDetail(1)
  await page.loadDetail(2)
  await page.toggleSubscription()
  assert.deepEqual(actions, [])
  resolve([])
  await pending
  await page.toggleSubscription()
  assert.deepEqual(actions, [2])
})

import * as episodes from '../src/utils/episodes.js'

function picker(resources, overrides = {}) {
  const actions = []
  const state = setup('components/EpisodePicker.vue', 'const props =', '</script>', {
    ...episodes, onMounted() {}, onBeforeUnmount() {},
    defineProps: () => ({ resources, season:1, offset:0, totalEpisodes:12, ...overrides }),
    getAnimeProgress: async () => ({episodes:[]}), createDownload: async data => actions.push(data),
  }, 'fillAll,readyEpisodes,selectedEp,tiles,grouped,visibleTiles,page,selectEpisode,selected')
  return { ...state, actions }
}

function item(season, episode) {
  return { title:'S'+season+'E'+episode, magnet:'mock', parsed:{
    season, season_explicit:true, episode:String(episode), resolution:season===1?'1080p':'720p',
  }}
}

test('18 fill limits suggestions to the requested season', async () => {
  const ambiguous = item(1,2)
  ambiguous.parsed.season_explicit = false
  const view = picker([item(1,1),item(2,1),ambiguous], {season:2})
  await view.fillAll()
  assert.deepEqual(view.actions.map(a=>a.raw_title), ['S2E1'])
  assert.deepEqual(view.grouped.value.others.map(a=>a.title), ['S1E2'])
})

import { EventEmitter } from 'node:events'
test('27 desktop checks actual health payload', async () => {
  for (const [statusCode, body, state] of [
    [404, 'missing', 'occupied'], [200, '{}', 'occupied'],
    [200, '{"status":"ok","version":"1","schema_version":8}', 'ready'],
  ]) {
    const http = {get(url, opts, cb) {
      const res = Object.assign(new EventEmitter(), {statusCode, setEncoding() {}})
      cb(res)
      res.emit('data',body)
      res.emit('end')
      return new EventEmitter()
    }}
    const probe = setup('../../desktop/main.js', 'function checkLocalBackend', 'function sleep',
      {http,LOCAL_BACKEND_URL:'mock'}, 'checkLocalBackend')
    assert.equal(await probe.checkLocalBackend(), state)
  }
})

test('29 split releases have stable numbers in any order', () => {
  for (const titles of [['前篇','后篇'],['前篇','中篇','后篇'],['上集','中集','下集']]) {
    const input = titles.map(title => ({ title, magnet:'x' })).reverse()
    const {parts} = episodes.groupByPart(input, {})
    assert.deepEqual(parts.map(p=>p.label), titles)
    assert.deepEqual(parts.map(p=>p.order), titles.map((_,i)=>i+1))
  }
})

test('31 selecting and filling episodes across 200', async () => {
  const numbers = [199, 200, 201, 202, 203]
  const view = picker(numbers.map(n => item(1,n)), { totalEpisodes:203 })
  assert.equal(view.selectedEp.value,203)
  assert.deepEqual(view.visibleTiles.value.map(t=>t.ep),[201,202,203])
  for (const ep of numbers) {
    view.page.value = Math.ceil(ep/100)
    assert.ok(view.visibleTiles.value.some(t=>t.ep===ep))
    view.selectEpisode(ep)
    assert.equal(view.selected.value.best.title,'S1E'+ep)
  }
  view.page.value = 1
  assert.equal(view.selectedEp.value,203)
  assert.deepEqual(view.readyEpisodes.value,numbers)
  await view.fillAll()
  assert.deepEqual(view.actions.map(a=>a.raw_title), numbers.map(n=>'S1E'+n))
})

test('17 a late detail response cannot replace the current subject', async () => {
  let resolve
  const slow = new Promise(r => { resolve = r })
  const page = setup('views/AnimeDetailView.vue', 'const detail =', 'watch(', {
    window: {history:{}}, getAnimeDetail: id => id === 1 ? slow : {id,title:'B'},
    getSubscriptions: async () => [{id:20,bangumi_id:2}],
    searchResources: async () => ({items:[]}),
  }, 'loadDetail,detail,subscription')
  const first = page.loadDetail(1)
  await page.loadDetail(2)
  resolve({id:1,title:'A'})
  await first
  assert.equal(page.detail.value.id,2)
  assert.equal(page.subscription.value.id,20)
})

test('23 pending filter and page survive a slow earlier response', async () => {
  let resolve
  const pending = new Promise(r => { resolve = r })
  const calls = []
  const screen = setup('views/DownloadsView.vue', 'const route =', 'function formatBytes', {
    useRoute: () => ({query:{attention:'1'}}),
    getDownloads: params => {
      calls.push(params)
      return calls.length === 1 ? pending : {items:[{id:2}],has_more:false}
    },
  }, 'page,fetchList,items')
  const first = screen.fetchList()
  await screen.fetchList({silent:true})
  screen.page.value = 2
  await screen.fetchList()
  resolve({items:[{id:1}],has_more:true})
  await first
  assert.deepEqual(calls, [
    {attention:true,offset:0,limit:100}, {attention:true,offset:100,limit:100},
  ])
  assert.equal(screen.items.value[0].id,2)
})

test('episodes show as soon as one resource site answers', async () => {
  let resolveMikan
  const mikan = new Promise(r => { resolveMikan = r })
  const page = setup('views/AnimeDetailView.vue', 'const detail =', 'watch(', {
    window: {history:{}}, getAnimeDetail: async id => ({id,title:'Show'}), getSubscriptions: async () => [],
    searchResources: async (q, {source}) => source === 'mikan'
      ? mikan : {items:[{title:'d',info_hash:'x',magnet:'m'}]},
  }, 'loadDetail,resources,pendingSources,resourceLoading')
  await page.loadDetail(1)
  await new Promise(r => setTimeout(r))
  assert.deepEqual(page.resources.value.map(r=>r.title), ['d'])
  assert.deepEqual(page.pendingSources.value, ['mikan'])
  resolveMikan({items:[{title:'k',info_hash:'x'},{title:'k2',info_hash:'y'}]})
  await new Promise(r => setTimeout(r))
  assert.deepEqual(page.resources.value.map(r=>[r.title,r.magnet]), [['k','m'],['k2',undefined]])
  assert.equal(page.resourceLoading.value, false)
})

test('downloaded episodes stay visible without any resources', async () => {
  let mounted
  const state = setup('components/EpisodePicker.vue', 'const props =', '</script>', {
    ...episodes, onMounted: fn => { mounted = fn }, onBeforeUnmount() {},
    defineProps: () => ({ resources:[], season:1, offset:0, totalEpisodes:0, bangumiId:1 }),
    getAppSettings: async () => ({}),
    getAnimeProgress: async () => ({episodes:[{task_id:5,season:1,episode:'3',status:'organized',organize_status:'done'}]}),
  }, 'tiles,selected')
  mounted()
  await new Promise(r => setTimeout(r))
  assert.equal(state.tiles.value.length, 3)
  assert.equal(state.tiles.value[2].state, 'done')
  assert.equal(state.selected.value.task.task_id, 5)
})
