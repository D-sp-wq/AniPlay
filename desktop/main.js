// AniPlay 跨平台一体化桌面端主进程（Mac / Windows 共用，内置独立后端）
const { spawn } = require('node:child_process')
const fs = require('node:fs')
const http = require('node:http')
const path = require('node:path')
const { app, BrowserWindow, ipcMain, shell } = require('electron')

const LOCAL_BACKEND_URL = 'http://127.0.0.1:8000/api/health'
let backendProcess = null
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
    configured: Boolean(serverUrl),
  }
})

function checkLocalBackend() {
  return new Promise((resolve) => {
    const req = http.get(LOCAL_BACKEND_URL, { timeout: 1000 }, (res) => {
      res.resume()
      resolve(res.statusCode >= 200 && res.statusCode < 500)
    })
    req.on('error', () => resolve(false))
    req.on('timeout', () => {
      req.destroy()
      resolve(false)
    })
  })
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

async function waitForBackendReady(maxWaitMs = 4000) {
  const deadline = Date.now() + maxWaitMs
  while (Date.now() < deadline) {
    if (await checkLocalBackend()) return true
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
  if (await checkLocalBackend()) return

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
    await waitForBackendReady()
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
  await waitForBackendReady()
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

function createWindow() {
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

  // 外部链接（如 Bangumi 条目页）交由系统默认浏览器打开；iina:// 交给 IINA 播放
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url) || /^iina:\/\/weblink\?/i.test(url)) {
      shell.openExternal(url)
    }
    return { action: 'deny' }
  })

  const remote = readDesktopConfig().serverUrl
  if (process.env.ANIPLAY_DESKTOP_DEV === '1') {
    mainWindow.loadURL('http://127.0.0.1:5173')
  } else if (remote) {
    // 直接打开远程服务（手机）自带的网页：和浏览器访问完全一样，没有跨域限制，
    // 手机上更新后这里自动就是最新界面。连不上时显示等待页并自动重试。
    loadRemote(mainWindow, remote)
  } else {
    mainWindow.loadFile(resolveRendererEntry())
  }

  mainWindow.on('closed', () => {
    mainWindow = null
  })
}

app.whenReady().then(async () => {
  await ensureLocalBackend()
  createWindow()

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow()
    }
  })
})

app.on('before-quit', stopLocalBackend)

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit()
  }
})
