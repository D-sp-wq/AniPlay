// 浏览器按网站保存，桌面版由主进程按后端保存（不依赖本地代理端口）。
export const preferenceStore = globalThis.aniplayDesktop?.storage ?? globalThis.localStorage
