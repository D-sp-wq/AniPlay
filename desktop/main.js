// AniPlay 跨平台一体化桌面端主进程（Mac / Windows 共用，内置独立后端）
const { spawn } = require('node:child_process')
const fs = require('node:fs')
const http = require('node:http')
const https = require('node:https')
const path = require('node:path')
const { app, BrowserWindow, ipcMain, shell, dialog } = require('electron')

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

ipcMain.on('aniplay:get-config', (event) => {
  const { serverUrl } = readDesktopConfig()
  event.returnValue = {
    defaultServerUrl: serverUrl || 'http://127.0.0.1:8000',
    remoteServerUrl: serverUrl,
    configured: Boolean(serverUrl),
    proxyMode: true,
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
  if (readDesktopConfig().serverUrl) return // 已配置远程服务（手机），不需要本机后端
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

// 本地轻量服务：从磁盘毫秒级加载前端界面，并把 /api/* 直接转发到手机或本机后端（Mac/Windows 通用，无跨域问题）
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

  const remote = readDesktopConfig().serverUrl
  if (process.env.ANIPLAY_DESKTOP_DEV === '1') {
    mainWindow.loadURL('http://127.0.0.1:5173')
  } else {
    // 统一从本地磁盘加载前端，仅将 /api/* 转发到远程手机或本机后端
    const shellUrl = await startLocalShellServer(remote || 'http://127.0.0.1:8000')
    mainWindow.loadURL(shellUrl)
  }

  mainWindow.on('closed', () => {
    mainWindow = null
  })
}

app.whenReady().then(async () => {
  try {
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
