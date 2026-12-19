import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { ref, computed, watch } from 'vue'

// 用受控的 API 响应运行组件的 setup 逻辑，不向外部服务器发送请求。
function setup(path, start, end, mocks, exports) {
  const source = readFileSync(new URL('../src/' + path, import.meta.url), 'utf8')
  const scope = { ref, computed, watch, ...mocks }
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
  }, 'fillAll,readyEpisodes,selectedEp,tiles,grouped')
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
