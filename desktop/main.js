// AniPlay 跨平台桌面端主进程（Mac / Windows 共用）
const { spawn } = require('node:child_process')
const fs = require('node:fs')
const http = require('node:http')
const path = require('node:path')
const { app, BrowserWindow, shell } = require('electron')

const LOCAL_BACKEND_URL = 'http://127.0.0.1:8000/api/health'
let backendProcess = null
let mainWindow = null

function checkLocalBackend() {
  return new Promise((resolve) => {
    const req = http.get(LOCAL_BACKEND_URL, { timeout: 1200 }, (res) => {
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
  const alreadyUp = await checkLocalBackend()
  if (alreadyUp) return

  // 开发或源码运行模式下，如果同级存在 backend/app/main.py，则自动拉起本地后端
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

  // 外部链接（如 Bangumi 条目页）交由系统默认浏览器打开
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) {
      shell.openExternal(url)
    }
    return { action: 'deny' }
  })

  if (process.env.ANIPLAY_DESKTOP_DEV === '1') {
    mainWindow.loadURL('http://127.0.0.1:5173')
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
