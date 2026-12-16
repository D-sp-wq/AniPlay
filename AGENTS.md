# AGENTS.md — AniPlay 智能体协作规则

本文件面向所有参与 **AniPlay** 开发与维护的 AI 智能体（Coding Agents）与协作者。任何智能体在修改代码或规划任务前，**必须先阅读本文件与 [`docs/PLAN.md`](./docs/PLAN.md)**。

---

## 1. 项目定位与核心原则

- **项目名称**：AniPlay（跨平台自动追番、番剧浏览与下载管理工具）
- **目标用户与运行环境**：
  - 开发者主要在 **macOS** 上开发与调试，程序长期运行在 **已 root 的旧安卓机** 上：通过 [homedroid](https://github.com/sudiptacmd/homedroid) 提供的 Alpine Linux（musl、arm64、proot）环境运行，复用其 qBittorrent、Jellyfin、Tailscale 模块。用户在 iPad / iPhone / Mac 上通过浏览器和 Jellyfin 客户端访问。详见 `docs/PLAN.md` 第 1 节。
  - 项目主人处于编程入门阶段，**清晰、简单、可理解、易维护** 优先于过度设计与炫技。
- **核心架构原则**：
  1. **跨平台优先**：禁止硬编码操作系统路径分隔符（必须使用 `pathlib.Path`）、禁止假设只在某一个系统上运行（代码需同时能在 macOS 开发环境和手机上的 Alpine Linux 中运行，并保持 Windows 兼容）、所有路径都做成配置项、外部二进制必须按平台适配。
  2. **模块解耦**：数据源（Mikan / DMHY / Nyaa）、下载器（默认 homedroid 的 `qBittorrent` / 可选 `aria2`）、标题解析、文件整理各自保持清晰接口，避免耦合。
  3. **零重型依赖**：坚持 SQLite 单文件数据库与轻量本地服务，不引入必须依赖 Docker / Redis / MySQL 的重型组件。
  4. **循序渐进**：严格按 `docs/PLAN.md` 的 Phase 顺序推进，不提前引入当前阶段不需要的复杂度。

---

## 2. 技术栈约定

| 模块 | 选型 | 规范要求 |
| :--- | :--- | :--- |
| **后端** | Python 3.11+ / FastAPI / SQLite / APScheduler | 统一使用 `async/await` 与类型注解（Type Hints）；使用 `pydantic` 校验请求与响应模型 |
| **前端** | Vue 3 / Vite / Tailwind CSS | 使用 `<script setup>` 组合式 API；页面与组件职责单一；界面简洁现代、响应式适配桌面与平板 |
| **下载层** | `qBittorrent`（默认，homedroid 模块） / `aria2`（可选） | 所有下载器实现统一的抽象基类 `BaseDownloader` |
| **资源源** | Mikan / DMHY / Nyaa | 所有资源站实现统一的抽象基类 `BaseSource` |

---

## 3. 智能体协作工作流

### 3.1 接手任务前（必做）
1. 阅读 `AGENTS.md` 和 `docs/PLAN.md`，确认当前所处 Phase 和已完成项。
2. 检查 `git status` 和最近提交记录，避免覆盖未提交的改动。
3. 改动涉及多个文件或新增模块时，**先向用户给出简短实现方案**，确认后再动手。

### 3.2 多智能体 / 多任务协作规则
- **明确边界**：如果拆分多个子智能体并行工作（例如：后端 API 与前端页面并行），必须先约定好 **API 接口契约（URL、请求参数、返回 JSON 结构）**，并避免多个智能体同时修改同一文件。
- **状态同步**：每完成一个子任务或阶段性里程碑，及时更新 `docs/PLAN.md` 中的复选框（`[ ]` -> `[x]`），让下一个接手的智能体（或在另一台电脑上的智能体）能无缝衔接。
- **变更说明清晰**：向用户汇报时，用通俗易懂的语言解释“改了什么、为什么这样改、怎么启动验证”，尽量避免堆砌生僻术语。

### 3.3 编码与质量规范
- **路径处理**：Python 中一律使用 `pathlib.Path`，禁止手拼 `\` 或 `/`；文件整理优先通过 qBittorrent 接口改名/移动；需要直接操作文件时，链接失败（proot 下的模拟硬链接、跨盘、FAT32/exFAT）要自动回退为复制/移动，这是常规路径（见 `docs/PLAN.md` 4.5 节），同时兼顾 macOS / Windows 的权限差异。
- **错误处理与日志**：网络请求（Bangumi API、RSS 源、下载器 RPC）必须设置超时（timeout）与异常捕获，不能因为单个站点超时导致整个服务崩溃。
- **配置与密钥安全**：严禁将个人代理密码、API Token、qBittorrent 密码写入代码仓库；敏感配置一律存入本地 SQLite 或 `.env`（已被 `.gitignore` 忽略）。
- **最小化修改**：只改与当前任务相关的代码，不顺手重构无关文件。

---

## 4. 验证与自测要求

每次完成功能开发后，智能体必须在交付前完成以下验证（至少满足对应层级的检查）：
- **后端改动**：启动 FastAPI 服务或运行单元测试，验证新增接口返回正确数据结构与边界错误处理。
- **前端改动**：确保 `npm run build`（或对应构建命令）无报错，关键交互路径可用。
- **跨平台检查**：确认没有引入仅限某个系统的 shell 命令（如 `rm -rf`、`ln -s` 直接调用等，优先使用 Python 标准库 `os.link`、`shutil`）。
- **手机兼容检查**：新增 Python 依赖前，确认它有 `musllinux` arm64 预编译包（手机上的 Alpine 不便编译）；涉及文件链接的功能要考虑 proot 下没有真正硬链接的情况（见 `docs/PLAN.md` 4.5 节）。

---

## 5. Git 提交与分支规范

- **默认分支**：`main`（保持可运行状态）。
- **提交信息格式**（Conventional Commits）：
  - `feat: 新增功能`（如 `feat: add Bangumi seasonal calendar API`）
  - `fix: 修复问题`（如 `fix: handle Windows path in organizer`）
  - `docs: 文档更新`（如 `docs: update Phase 1 progress in PLAN.md`）
  - `refactor: 代码重构`
  - `chore: 工程配置/依赖更新`
- **禁止提交大文件与运行数据**：`*.db`、`downloads/`、`node_modules/`、`.venv/`、`backend/bin/` 下的二进制文件均不得提交到 Git。

---

## 6. 沟通与提问原则

- 当需求存在多种合理做法（例如 UI 交互细节、重命名格式、默认策略）时，主动给出 **推荐方案 + 简明理由**，让用户做选择题而非开放题。
- 当遇到外部环境依赖（如登录 GitHub、配置代理、下载平台二进制）受阻时，明确告知用户原因及最简操作步骤，不绕过安全限制。
