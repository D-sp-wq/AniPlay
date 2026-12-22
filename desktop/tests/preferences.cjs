// 在构建前端后用 node desktop/tests/preferences.cjs 运行。四次独立启动，使用临时用户目录和回环服务器。
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const assert = require('node:assert/strict')
const http = require('node:http')
const { spawn } = require('node:child_process')

async function run() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'aniplay-qa-'))
  // 桌面端直接打开这台服务的网页，所以测试服务器也要像手机后端一样提供前端文件
  const dist = path.join(__dirname, '..', '..', 'frontend', 'dist')
  const servers = [0, 1].map(() => http.createServer((req, res) => {
    const name = req.url.split('?')[0]
    if (!name.startsWith('/api/')) {
      const file = path.join(dist, name === '/' ? 'index.html' : name)
      const type = {'.html':'text/html','.js':'text/javascript','.css':'text/css','.svg':'image/svg+xml'}[path.extname(file)]
      if (!fs.existsSync(file)) { res.writeHead(404); return res.end() }
      res.writeHead(200, {'Content-Type': type || 'application/octet-stream'})
      return res.end(fs.readFileSync(file))
    }
    res.writeHead(200, {'Content-Type':'application/json'})
    res.end(JSON.stringify({items:[], days:[], status:'ok'}))
  }))
  try {
    for (const server of servers) await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
    for (const stage of ['set', 'restore', 'restore', 'other']) {
      const port = servers[Number(stage === 'other')].address().port
      fs.writeFileSync(path.join(dir,'config.json'), JSON.stringify({serverUrl:'http://127.0.0.1:'+port}))
      const child = spawn(require('electron'), ['--use-mock-keychain', __filename, dir, stage], {
        stdio:'inherit', timeout:20000, env:{...process.env, ANIPLAY_DESKTOP_DEV:'0'},
      })
      assert.equal(await new Promise(resolve => child.once('exit',resolve)), 0)
      for (const file of fs.readdirSync(dir).filter(f => f.startsWith('preferences-'))) {
        assert.ok(!fs.readFileSync(path.join(dir,file),'utf8').includes('qa-token'))
      }
    }
  } finally {
    for (const server of servers) server.close()
    fs.rmSync(dir, {recursive:true, force:true})
  }
}

if (!process.versions.electron) {
  run().catch(err => { console.error(err); process.exitCode = 1 })
} else {
  const { app, session, safeStorage } = require('electron')
  const [dir, stage] = process.argv.slice(-2)
  app.setPath('userData', dir)
  app.whenReady().then(() => {
    session.defaultSession.webRequest.onBeforeRequest((details, cb) => {
      cb({cancel: !details.url.startsWith('http://127.0.0.1:')})
    })
  })
  app.on('browser-window-created', (_, win) => {
    win.webContents.once('did-finish-load', async () => {
      try {
        const check = await win.webContents.executeJavaScript(`(() => {
          const store = window.aniplayDesktop.storage
          const keys = ['aniplay:theme','aniplay:externalPlayer','aniplay:token:same-origin']
          if ('${stage}' === 'set') {
            keys.forEach((key,i) => store.setItem(key,['dark','vlc','qa-token'][i]))
          }
          return {port:location.port, dark:document.documentElement.classList.contains('dark'),
            configured:window.aniplayDesktop.configured, values:keys.map(key=>store.getItem(key))}
        })()`)
        console.log(stage, check.port, 'encryption', safeStorage.isEncryptionAvailable())
        assert.equal(check.configured,true)
        if (stage === 'restore') assert.equal(check.dark,true)
        const token = stage === 'set' || safeStorage.isEncryptionAvailable() ? 'qa-token' : null
        assert.deepEqual(check.values,stage === 'other' ? [null,null,null] : ['dark','vlc',token])
        app.quit()
      } catch (error) {
        console.error(error)
        app.exit(1)
      }
    })
  })
  require('../main.js')
}
