// 预加载脚本：向前端页面安全暴露桌面端环境标识和默认后端地址
const { contextBridge, ipcRenderer } = require('electron')

// 默认后端地址来自主进程读取的 config.json（没配置时是本机自带后端）
const config = ipcRenderer.sendSync('aniplay:get-config')

contextBridge.exposeInMainWorld('aniplayDesktop', {
  platform: process.platform,
  defaultServerUrl: config.defaultServerUrl,
  configured: config.configured, // 已在 config.json 里写好服务器地址
})
