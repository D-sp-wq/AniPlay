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
