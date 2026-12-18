// 预加载脚本：向前端页面安全暴露桌面端环境标识和默认后端地址
const { contextBridge } = require('electron')

contextBridge.exposeInMainWorld('aniplayDesktop', {
  platform: process.platform,
  defaultServerUrl: 'http://127.0.0.1:8000',
})
