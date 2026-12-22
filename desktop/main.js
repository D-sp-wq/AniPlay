// AniPlay 跨平台一体化桌面端主进程（Mac / Windows 共用，内置独立后端）
const { spawn } = require('node:child_process')
const fs = require('node:fs')
const http = require('node:http')
const https = require('node:https')
const path = require('node:path')
const { createHash } = require('node:crypto')
const { app, BrowserWindow, ipcMain, shell, dialog, safeStorage } = require('electron')

const LOCAL_BACKEND_URL = 'http://127.0.0.1:8000/api/health'
const ALLOWED_EXTERNAL_PROTOCOLS = /^(?:https?|iina|infuse|potplayer|vlc|mpv):\/\//i
let backendProcess = null
let localShellServer = null
let localShellUrl = ''
let mainWindow = null

// 桌面端配置：<用户数据目录>/config.json，例如 {"serverUrl": "http://192.168.1.100:8001"}。
// 写了 serverUrl，桌面端就只当“遥控器”直连那台服务（手机），不再启动自带的本机后端；
// 没写则保持旧行为：自带本机后端，数据存在本机。
function readDesktopConfig() {
  try {
    const raw = fs.readFileSync(path.join(app.getPath('userData'), 'config.json'), 'utf-8')
    const parsed = JSON.parse(raw)
    const serverUrl = typeof parsed.serverUrl === 'string' ? parsed.serverUrl.trim().replace(/\/+$/, '') : ''
    return { serverUrl: /^https?:\/\//i.test(serverUrl) ? serverUrl : '' }
  } catch {
    return { serverUrl: '' }
  }
}

// 代理每次启动的端口可能不同。按实际后端隔离偏好，令牌只以系统加密后的形式落盘。
let serverUrl = ''
let preferences = {}
const preferenceKeys = new Set([
  'aniplay:theme', 'aniplay:externalPlayer', 'aniplay:onboarded',
  'aniplay:profiles', 'aniplay:activeProfileId', 'aniplay:serverUrl', 'aniplay_recent_searches',
])

function preferencePath() {
  const id = createHash('sha256').update(serverUrl || 'local').digest('hex')
  return path.join(app.getPath('userData'), `preferences-${id}.json`)
}

function canSaveToken() {
  return safeStorage.isEncryptionAvailable() &&
    (process.platform !== 'linux' || safeStorage.getSelectedStorageBackend() !== 'basic_text')
}

function loadPreferences() {
  const values = {}
  try {
    const saved = JSON.parse(fs.readFileSync(preferencePath(), 'utf8'))
    for (const [key, value] of Object.entries(saved)) {
      if (typeof value !== 'string') continue
      if (preferenceKeys.has(key)) values[key] = value
      if (key.startsWith('aniplay:token:') && canSaveToken()) {
        try { values[key] = safeStorage.decryptString(Buffer.from(value, 'base64')) }
        catch { /* 系统密钥变更后重新登录 */ }
      }
    }
  } catch { /* 首次运行或偏好文件不可读 */ }
  return values
}

function trustedRenderer(event) {
  // 页面来自：开发服务器、config.json 里写的那台服务（手机），或本机的壳服务
  let origin = localShellUrl
  if (process.env.ANIPLAY_DESKTOP_DEV === '1') origin = 'http://127.0.0.1:5173'
  else if (serverUrl) origin = new URL(serverUrl).origin
  return Boolean(origin && event.sender === mainWindow?.webContents &&
    event.senderFrame === event.sender.mainFrame && event.senderFrame.url.startsWith(origin + '/'))
}

ipcMain.on('aniplay:preference', (event, key, value) => {
  event.returnValue = false
  if (!trustedRenderer(event) || typeof key !== 'string' ||
      !(preferenceKeys.has(key) || key.startsWith('aniplay:token:')) ||
      !(value === null || typeof value === 'string')) return
  if (value === null) delete preferences[key]
  else preferences[key] = value
  const saved = { ...preferences }
  try {
    for (const [name, token] of Object.entries(saved)) {
      if (!name.startsWith('aniplay:token:')) continue
      if (canSaveToken()) {
        saved[name] = safeStorage.encryptString(token).toString('base64')
      } else delete saved[name] // 无系统密钥时仅在本次会话保留登录
    }
    const file = preferencePath()
    fs.writeFileSync(file + '.tmp', JSON.stringify(saved), { mode: 0o600 })
    fs.renameSync(file + '.tmp', file)
  } catch (error) {
    console.warn('保存桌面偏好失败', error.code)
  }
})

ipcMain.on('aniplay:get-config', (event) => {
  if (!trustedRenderer(event)) {
    event.returnValue = {}
    return
  }
  event.returnValue = {
    defaultServerUrl: serverUrl || 'http://127.0.0.1:8000',
    remoteServerUrl: serverUrl,
    configured: Boolean(serverUrl),
    proxyMode: true,
    preferences,
  }
})

ipcMain.handle('aniplay:open-external', async (_event, url) => {
  if (typeof url !== 'string' || !ALLOWED_EXTERNAL_PROTOCOLS.test(url)) {
    return false
  }
  await shell.openExternal(url)
  return true
})

function checkLocalBackend() {
  return new Promise((resolve) => {
    const req = http.get(LOCAL_BACKEND_URL, { timeout: 1000 }, (res) => {
      let body = ''
      res.setEncoding('utf8')
      res.on('data', (part) => {
        if (body.length < 4096) body += part
      })
      res.on('error', () => resolve('occupied'))
      res.on('end', () => {
        try {
          const data = JSON.parse(body)
          if (res.statusCode === 200 && data.status === 'ok' && typeof data.version === 'string'
              && Number.isInteger(data.schema_version)) return resolve('ready')
        } catch { /* 其他应用可能返回 HTML */ }
        resolve('occupied')
      })
    })
    req.on('error', (err) => resolve(err.code === 'ECONNREFUSED' ? 'offline' : 'occupied'))
    req.on('timeout', () => {
      resolve('occupied')
      req.destroy()
    })
  })
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

async function waitForBackendReady(maxWaitMs = 4000) {
  const deadline = Date.now() + maxWaitMs
  while (Date.now() < deadline) {
    if (await checkLocalBackend() === 'ready') return true
    await sleep(300)
  }
  return false
}

function findPythonExecutable(backendDir) {
  const candidates =
    process.platform === 'win32'
      ? [path.join(backendDir, '.venv', 'Scripts', 'python.exe'), 'python']
      : [path.join(backendDir, '.venv', 'bin', 'python'), 'python3', 'python']

  for (const candidate of candidates) {
    if (path.isAbsolute(candidate)) {
      if (fs.existsSync(candidate)) return candidate
    } else {
      return candidate
    }
  }
  return null
}

async function ensureLocalBackend() {
  if (process.env.ANIPLAY_NO_AUTO_BACKEND === '1') return
  if (serverUrl) return // 已配置远程服务（手机），不需要本机后端
  const state = await checkLocalBackend()
  if (state === 'ready') return
  if (state === 'occupied') throw new Error('本机 8000 端口已占用或服务没有正确响应，请检查后重试。')

  if (app.isPackaged) {
    const exeName = process.platform === 'win32' ? 'aniplay-server.exe' : 'aniplay-server'
    const serverExe = path.join(process.resourcesPath, 'server', exeName)
    if (!fs.existsSync(serverExe)) return

    const userDataDir = path.join(app.getPath('userData'), 'data')
    fs.mkdirSync(userDataDir, { recursive: true })

    backendProcess = spawn(serverExe, [], {
      cwd: path.dirname(serverExe),
      env: {
        ...process.env,
        ANIPLAY_HOST: '127.0.0.1',
        ANIPLAY_PORT: '8000',
        ANIPLAY_DATA_DIR: userDataDir,
        ANIPLAY_FRONTEND_DIR: path.join(__dirname, 'renderer'),
      },
      stdio: 'ignore',
      windowsHide: true,
    })
    backendProcess.on('error', () => {
      backendProcess = null
    })
    if (!await waitForBackendReady()) throw new Error("本机 AniPlay 服务未就绪，请检查启动日志。")
    return
  }

  // 开发模式：同级存在 backend/app/main.py 时自动拉起本地 Python 后端
  const backendDir = path.resolve(__dirname, '..', 'backend')
  const entryFile = path.join(backendDir, 'app', 'main.py')
  if (!fs.existsSync(entryFile)) return

  const pythonBin = findPythonExecutable(backendDir)
  if (!pythonBin) return

  backendProcess = spawn(pythonBin, ['-m', 'app.main'], {
    cwd: backendDir,
    stdio: 'ignore',
    windowsHide: true,
  })
  backendProcess.on('error', () => {
    backendProcess = null
  })
  if (!await waitForBackendReady()) throw new Error("本机 AniPlay 服务未就绪，请检查启动日志。")
}

function stopLocalBackend() {
  if (!backendProcess) return
  try {
    backendProcess.kill()
  } catch {
    // 进程已退出时忽略
  }
  backendProcess = null
}

function resolveRendererEntry() {
  const packagedEntry = path.join(__dirname, 'renderer', 'index.html')
  if (fs.existsSync(packagedEntry)) return packagedEntry
  return path.join(__dirname, '..', 'frontend', 'dist', 'index.html')
}

const MIME_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
}

function proxyApiRequest(req, res, targetBaseUrl) {
  let target
  try {
    target = new URL(req.url || '/', targetBaseUrl)
  } catch {
    res.writeHead(502, { 'Content-Type': 'application/json; charset=utf-8' })
    res.end(JSON.stringify({ detail: `服务器地址无效：${targetBaseUrl}` }))
    return
  }

  const headers = {}
  for (const [key, value] of Object.entries(req.headers)) {
    const lower = key.toLowerCase()
    if (
      lower === 'host' ||
      lower === 'origin' ||
      lower === 'referer' ||
      lower === 'connection' ||
      lower.startsWith('sec-fetch-')
    ) {
      continue
    }
    headers[key] = value
  }
  headers.host = target.host

  const transport = target.protocol === 'https:' ? https : http
  const upstream = transport.request(
    {
      protocol: target.protocol,
      hostname: target.hostname,
      port: target.port || (target.protocol === 'https:' ? 443 : 80),
      method: req.method,
      path: `${target.pathname}${target.search}`,
      headers,
      timeout: 300_000,
    },
    (upstreamRes) => {
      res.writeHead(upstreamRes.statusCode || 502, upstreamRes.headers)
      upstreamRes.pipe(res)
    },
  )

  upstream.on('timeout', () => {
    upstream.destroy(new Error('timeout'))
  })

  upstream.on('error', (err) => {
    if (res.headersSent) {
      res.end()
      return
    }
    res.writeHead(502, { 'Content-Type': 'application/json; charset=utf-8' })
    res.end(
      JSON.stringify({
        detail: `连不上 AniPlay 服务（${targetBaseUrl}），请确认手机已开机且在同一网络（${err.message}）`,
      }),
    )
  })

  req.pipe(upstream)
}

function serveStaticFile(req, res, rendererDir) {
  const rawPath = (req.url || '/').split('?')[0]
  let decodedPath = '/'
  try {
    decodedPath = decodeURIComponent(rawPath)
  } catch {
    decodedPath = '/'
  }
  const relPath = decodedPath.replace(/^\/+/, '') || 'index.html'
  const candidate = path.resolve(rendererDir, relPath)
  const safePrefix = rendererDir.endsWith(path.sep) ? rendererDir : `${rendererDir}${path.sep}`
  let filePath = candidate.startsWith(safePrefix) && fs.existsSync(candidate) && fs.statSync(candidate).isFile()
    ? candidate
    : path.join(rendererDir, 'index.html')

  if (!fs.existsSync(filePath)) {
    res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' })
    res.end('Renderer bundle not found')
    return
  }

  const ext = path.extname(filePath).toLowerCase()
  res.writeHead(200, {
    'Content-Type': MIME_TYPES[ext] || 'application/octet-stream',
    'Cache-Control': ext === '.html' ? 'no-cache' : 'public, max-age=3600',
  })
  fs.createReadStream(filePath).pipe(res)
}

// 本地轻量服务：从磁盘毫秒级加载前端界面，并把 /api/* 直接转发到本机后端（Mac/Windows 通用，无跨域问题）
function startLocalShellServer(targetBaseUrl) {
  if (localShellServer && localShellUrl) return Promise.resolve(localShellUrl)
  const rendererDir = path.dirname(resolveRendererEntry())
  return new Promise((resolve, reject) => {
    const server = http.createServer((req, res) => {
      const urlPath = (req.url || '/').split('?')[0]
      if (urlPath === '/api' || urlPath.startsWith('/api/')) {
        proxyApiRequest(req, res, targetBaseUrl)
      } else {
        serveStaticFile(req, res, rendererDir)
      }
    })
    server.on('error', reject)
    server.listen(0, '127.0.0.1', () => {
      const addr = server.address()
      localShellServer = server
      localShellUrl = `http://127.0.0.1:${addr.port}`
      resolve(localShellUrl)
    })
  })
}

function stopLocalShellServer() {
  if (!localShellServer) return
  try {
    localShellServer.close()
  } catch {
    // 忽略关闭异常
  }
  localShellServer = null
  localShellUrl = ''
}

function waitingPage(url, reason) {
  const safeUrl = url.replace(/[<>&"]/g, '')
  const safeReason = String(reason || '').replace(/[<>&"]/g, '')
  const html = `<!doctype html><meta charset="utf-8"><title>AniPlay</title>
<body style="font-family:-apple-system,sans-serif;display:flex;height:100vh;margin:0;align-items:center;justify-content:center;background:#f8fafc;color:#334155">
<div style="text-align:center;max-width:420px"><h2>正在连接 AniPlay…</h2>
<p>连不上 ${safeUrl}<br>请确认手机已开机、和电脑在同一个 Wi-Fi（或已打开 Tailscale）。<br>这个页面每 3 秒自动重试。</p>
<p style="color:#94a3b8;font-size:12px">${safeReason}</p></div></body>`
  return 'data:text/html;charset=utf-8,' + encodeURIComponent(html)
}

function loadRemote(win, url) {
  let retryTimer = null
  win.webContents.on('did-fail-load', (_event, code, desc, failedUrl, isMainFrame) => {
    if (!isMainFrame || code === -3) return // -3 是主动取消
    if (failedUrl.startsWith('data:')) return
    win.loadURL(waitingPage(url, desc))
    clearTimeout(retryTimer)
    retryTimer = setTimeout(() => {
      if (!win.isDestroyed()) win.loadURL(url)
    }, 3000)
  })
  win.on('closed', () => clearTimeout(retryTimer))
  win.loadURL(url)
}

async function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1200,
    height: 820,
    minWidth: 800,
    minHeight: 600,
    title: 'AniPlay',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  })

  // 外部链接（如 Bangumi 条目页、播放器协议）交由系统处理
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (ALLOWED_EXTERNAL_PROTOCOLS.test(url)) {
      shell.openExternal(url)
    }
    return { action: 'deny' }
  })

  const remote = serverUrl
  if (process.env.ANIPLAY_DESKTOP_DEV === '1') {
    mainWindow.loadURL('http://127.0.0.1:5173')
  } else if (remote) {
    // 直接打开远程服务（手机）自带的网页：和浏览器访问完全一样，
    // 手机上更新后这里自动就是最新界面。连不上时显示等待页并自动重试。
    loadRemote(mainWindow, remote)
  } else {
    // 本机后端：从本地磁盘加载前端，把 /api/* 转发给它
    const shellUrl = await startLocalShellServer('http://127.0.0.1:8000')
    mainWindow.loadURL(shellUrl)
  }

  mainWindow.on('closed', () => {
    mainWindow = null
  })
}

app.whenReady().then(async () => {
  try {
    serverUrl = readDesktopConfig().serverUrl
    preferences = loadPreferences()
    await ensureLocalBackend()
  } catch (error) {
    dialog.showErrorBox('AniPlay 启动失败', error.message)
    app.quit()
    return
  }
  await createWindow()

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow()
    }
  })
})

app.on('before-quit', () => {
  stopLocalShellServer()
  stopLocalBackend()
})

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit()
  }
})
