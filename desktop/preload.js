// 预加载脚本：向前端页面安全暴露桌面端环境标识和默认后端地址
const { contextBridge, ipcRenderer } = require('electron')

// 默认后端地址来自主进程读取的 config.json（没配置时是本机自带后端）
const config = ipcRenderer.sendSync('aniplay:get-config')

const preferences = config.preferences || {}
function save(key, value) {
  if (value === null) delete preferences[key]
  else preferences[key] = value
  ipcRenderer.sendSync('aniplay:preference', key, value)
}

contextBridge.exposeInMainWorld('aniplayDesktop', {
  storage: {
    getItem: key => preferences[key] ?? null,
    setItem: (key, value) => save(key, String(value)),
    removeItem: key => save(key, null),
  },
  platform: process.platform,
  defaultServerUrl: config.defaultServerUrl,
  remoteServerUrl: config.remoteServerUrl || '',
  configured: config.configured, // 已在 config.json 里写好服务器地址
  proxyMode: Boolean(config.proxyMode), // 前端走本地磁盘，/api/* 由 Electron 主进程转发
  openExternal: (url) => ipcRenderer.invoke('aniplay:open-external', url),
})
