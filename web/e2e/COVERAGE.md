# 页面与业务操作覆盖

以 [当前路由配置](../src/routes.ts) 为入口。下表列出实际点击、观察或读回的业务行为。参数化会话、项目 ID 和相同控件在不同语言下的标签共用一行；标签页、子菜单、确认弹窗随其所属页面列出。原有 145 项是聊天、工作台、侧栏和语音的历史清单，不能作为整个平台功能的分母。

**怎样读这张表。** “页面”表示脚本实际通过界面触发并断言结果；“API 布置”表示通过 HTTP 建立前置状态，只有后面的界面动作计作页面覆盖；“故障注入”表示拦截了明确指定的请求、媒体设备或响应；“布局”表示只断言可见性、尺寸或文本换行。此文档是源码和测试的映射，某一部署的通过数以该部署的 Playwright 运行回执为准。

| 路由或页面 | 页面操作和结果断言 | 固定用例或步骤 | 边界 |
|---|---|---|---|
| `/login` | 注册、弱密码和重名验证、正常登录、无效旧密码被拒、退出后回到登录页；设备失效后提交受保护表单跳登录，同一标签换账号不显示旧项目 | [accounts](accounts.spec.ts) 的 registration rejects、signup、revoking one browser device；[sidebar](sidebar.spec.ts) 的 sign out | 其他设备撤销由 API 触发，页面上断言 401 后的用户体验 |
| `/forgot-password` / `/reset-password` | 从登录页发起、测试 SMTP 实际收到邮件、打开链接修改密码、旧会话失效、旧密码被拒及新密码登录 | [accounts](accounts.spec.ts) 的 SMTP links | 自然超时在后端用固定时钟验证。浏览器测试使用本机 Mailpit |
| `/verify-email` / `/confirm-email-change` | 从账号设置发信、在另一浏览器会话确认、确认链接重复使用被拒、换绑旧会话失效、新邮箱登录 | [accounts](accounts.spec.ts) 的 SMTP links | 邮件由隔离 SMTP 接收，使用专用测试账号 |
| `/` | 默认首页、历史固定到扩展工具页、已退役目的回退；全局未找到页返回首页 | [home-launch](home-launch.spec.ts)、[navigation-and-project-edit](navigation-and-project-edit.spec.ts) | 旧首页偏好由测试预置 |
| `/conversations` | 平台定位文案、通过加号选用资源、关闭后焦点返回、手写草稿不被覆盖、发首条消息、草稿、文件选择/撤销、创建或上传失败后携附件重试；缺凭据时禁用发送并打开模型设置；使用后端默认镜像，在会话中读回镜像特有内容 | [extensions-navigation](extensions-navigation.spec.ts)、[home-launch](home-launch.spec.ts)、[conversation-history](conversation-history.spec.ts)、[admin-settings](admin-settings.spec.ts) | 创建与上传失败、缺少模型凭据为受控响应；成功重试经过真实文件上传和模型读取 |
| 会话页 `/conversations/:conversationId`，消息与恢复 | 可见文字逐步增长、WebSocket delta、文件上传后真实读取、多轮、草稿刷新、冷历史首屏和向前翻页、并发追加去重、发消息或附件才恢复、恢复失败后重试 | [conversation-history](conversation-history.spec.ts)、[runtime-opening](runtime-opening.spec.ts)、[recovery-controls](recovery-controls.spec.ts) | 并发用例延迟真实历史响应；冷恢复错误通过移走本次测试会话的工作区触发真实 503，恢复目录后重试 |
| 会话页，操控 ACP | 实际工具运行中断、发替代指令、play 恢复；验证对话保持创建时的模型，普通用户无法覆盖执行设置；顶栏停止后旧容器消失，以同一 ID 重开换容器 | [acp-lifecycle](acp-lifecycle.spec.ts) 的 interrupt、resume、ordinary chat keeps the configured model、stop the runtime | 两渠道，需真实模型及能只读查询测试 daemon 的 Docker CLI |
| 会话页，活动与工作台 | 思考/工具详情、生成 Markdown/HTML、打印随机标记在终端读回、真实任务状态与压缩、用量、元数据、概览/右栏固定、空浏览器状态 | [conversation-controls](conversation-controls.spec.ts)、[workbench](workbench.spec.ts)、[sidebar](sidebar.spec.ts) 的 workspace menus | 实际输出断言与布局断言分别存在；任务工具依渠道选择 |
| 会话页，文件与浏览器标签 | 打开树、刷新、发现配置、隐藏树、切回、查看 Markdown、源码/预览切换、快速标签关闭、下载/另开独立 HTML；在文件查看器读取由沙箱 Git 命令生成的提交内容与工作区差异；实拍 PNG 字节与外部标签 URL 一致 | [conversation-controls](conversation-controls.spec.ts)、[recovery-controls](recovery-controls.spec.ts)、[workbench-data](workbench-data.spec.ts) | Git fixture 用已有公共 commit；截图需沙箱可访问固定地址测试夹具，见 [说明](acp-workbench.md)。真实远端 push/PR 不属于该验证 |
| 会话页，侧栏和菜单 | 单条、批量删除/取消；改名、归档/恢复、置顶/取消；标签增改删和筛选；选择项目创建、`@` 可见性、命令搜索与遮罩、布局/排序/年龄筛选；导出 Markdown/HTML/ZIP，快捷菜单填草稿 | [sidebar](sidebar.spec.ts)、[conversation-controls](conversation-controls.spec.ts)、[project-history-access](project-history-access.spec.ts) | 批量删除仅新建专用账号且删除前核对目标 ID；草稿菜单断言事件数未增加 |
| 会话页，麦克风和朗读 | 草稿追加、编辑及发送，真实 TTS 播放/续播、暂停/恢复、手机命中、刷新历史；无权限、录制失败、限流、坏音频、慢响应、切页、关闭能力 | [voice](voice.spec.ts) 的 live Chinese dictation、microphone permission、TTS retry | 真实模型服务与 Chromium 虚拟麦克风；故障用例明确注入。物理声学需人工 |
| `/conversations/:conversationId/panel` | 390px 下从聊天按钮进入独立面板路由，选终端、检查选中态，返回原会话和可编辑输入框 | [navigation-and-project-edit](navigation-and-project-edit.spec.ts) 的 on mobile | 其他各标签的业务读回见桌面套件 |
| `/customize` / `/mcp` | 侧栏一个扩展工具入口，页内技能与 MCP 切换，键盘方向键与回车、刷新和后退、手机切换；旧 `/skills` 地址打开技能标签 | [extensions-navigation](extensions-navigation.spec.ts)、[conversation-controls](conversation-controls.spec.ts)、[visual-layout](visual-layout.spec.ts) | 标签的角色、选中态和载入结果都有断言 |
| 扩展工具 · 技能 | 关键词和分类筛选、返回后还原焦点、个人与全局权限、创建、编辑、发布、启停、从全局版派生个人副本、恢复默认、删除、附件和回滚 | [extensions](extensions.spec.ts)、[extension-details](extension-details.spec.ts)、[registry-closure](registry-closure.spec.ts) | 档案保留父版本和已发布原版，另断言副本发布前无法试用。外部目录单独运行 |
| 扩展工具 · MCP | 搜索、个人及全局 CRUD、同名绑定、权限、筛选、启停、JSON 预览、实际工具探测、个人凭据。选历史版本后刷新，检查原版本仍然加载并实际调用工具 | [extensions](extensions.spec.ts)、[extension-details](extension-details.spec.ts)、[registry-closure](registry-closure.spec.ts) | 12 组外部真实用例覆盖 STDIO、HTTP 和 Bearer SSE。第三方 OAuth 账户需要服务商测试账号 |
| `/projects` | 创建项目、从列表进入项目、核对创建者自动成为所有者及唯一初始成员 | [project-members](project-members.spec.ts)、[project-history-access](project-history-access.spec.ts) | 创建后通过真实 API 核对成员 |
| `/projects/:projectId` | 编辑并取消或保存名称和描述；两栏搜索、批量加入、移出及保存、取消、所有者保护、非成员拒绝、删除确认；关联新建和迁移对话 | [navigation-and-project-edit](navigation-and-project-edit.spec.ts)、[project-members](project-members.spec.ts)、[project-history-access](project-history-access.spec.ts) | 桌面和移动端均验证实际交互，部分前置条件经 API 布置 |
| 项目详情，记忆文件 | 启用记忆、写入标记、在页面打开文件并比对内容；列表和文件读取各遇 503 时可点击重试 | [admin-settings](admin-settings.spec.ts) 的 personal settings；[recovery-controls](recovery-controls.spec.ts) 的 retry the failed project memory | 正常路径的文件由真实 API 上传；重试路径的错误与成功数据均为受控响应 |
| `/settings/account` / `/settings/appearance` | 头像进入、账号邮箱状态和安全、撤销设备、主题持久化、键盘与移动交互 | [accounts](accounts.spec.ts)、[settings-interactions](settings-interactions.spec.ts) | 真实会话和 SMTP 的证据见相应测试 |
| `/settings` / `/settings/llm` | 头像菜单进入个人设置；保存模型、原生沙箱校验、生效、明确恢复平台模型和移除确认 | [settings-interactions](settings-interactions.spec.ts)、[admin-settings](admin-settings.spec.ts) | 凭据从外部注入 |
| `/settings/agent-context` | 保存记忆开关、重开页面/创建会话读回实际引擎配置，检查项目记忆挂载；schema 请求返回 404 时显示提示，刷新后真实 schema 恢复并展示对应字段 | [admin-settings](admin-settings.spec.ts)、[context-schema](context-schema.spec.ts) | 404 为故障注入；字段覆盖以测试环境实际返回的 schema 为准 |
| `/manage/executors` / `/manage/users` | 管理员查看执行器和提供商，普通账号访问重定向；管理员创建、停用、重新启用账号及要求首次修改密码 | [settings-interactions](settings-interactions.spec.ts)、[visual-layout](visual-layout.spec.ts)、[admin-settings](admin-settings.spec.ts) | 查看切换无写副作用，平台模型激活由独立用例验证 |
| `/manage/models` | 管理员创建、编辑、凭据遮盖、启停、设默认，用实际模型回复确认；普通账号权限及窄屏布局 | [admin-settings](admin-settings.spec.ts) 的 manage a real platform model endpoint；[visual-layout](visual-layout.spec.ts) | 视觉用例只打开弹窗，真实保存和业务结果由前者验证 |
| `/manage/sandbox` | 限额、运行中和审计三页签；平台与用户配额增改删、非法输入、强停取消及确认、审计筛选翻页、普通账号和未登录拒绝、键盘与窄屏 | [admin-sandbox](admin-sandbox.spec.ts) | 真实保存后重读 API，强停后核对 Docker，审计核对操作者及变更前后值。镜像 Profile 管理仍隐藏 |
| 沙箱生命周期 | 配额压力下停止空闲实例并保留历史、WebSocket 租约和活跃 turn 保护、worker 对账消失及孤儿容器、六路并发恢复、`stuck` 状态显示 | [sandbox-lifecycle](sandbox-lifecycle.spec.ts) | 只在本次创建的会话与容器上注入故障；用部署实际运行的 worker 和管理接口核对结果 |
| 派生镜像 | 浏览器核实管理菜单、命令搜索、新对话选择器及旧页面均已隐藏。通过 API 创建、检查失败日志、修正重建、设/取消默认及删除保护。首页发送消息后读出默认镜像内的标记，并通过 Docker inspect 核对 CPU 1400m、内存 1800 MiB、PID 上限 490 | [admin-settings](admin-settings.spec.ts)、[visual-layout](visual-layout.spec.ts) | 检查运行容器的实际配置；资源耗尽时的行为另计 |
| `/automations` | 创建前校验 cron/时区、配置修改、暂停/重新启用、查看禁用原因、立即执行、失败回执、定时 tick 真正触发、打开结果会话、删除；在两渠道对话中盲查/创建/暂停 | [automations](automations.spec.ts)、[scheduled-chat](scheduled-chat.spec.ts) | 错过时间、夏令时、同 tick 竞争及工作进程中断等调度时钟边界另看后端测试；页面可点不等于已测试故障恢复 |
| 全局 `*` | 错误路径在应用外壳中展示未找到页，主页链接到可用的首页 | [navigation-and-project-edit](navigation-and-project-edit.spec.ts) | 与项目详情的“无权限或项目缺失”提示分别测试 |

## 仍需区分的覆盖边界

- [access](../api-e2e/access.spec.ts) 经真实 REST 接口核对账号、角色权限、API Key、限流、密码修改与撤销。[system](../api-e2e/system.spec.ts) 验证健康、就绪、OpenAPI、个人 Skill 改名和公开 MCP 保存前的工具发现。完整入口 `npm run test:e2e:all` 串行执行平台、API、12 个外部目录场景，各自出具结果。
- 个人偏好的底层 API 专项由 [preferences.spec.ts](../api-e2e/preferences.spec.ts) 执行。它创建两个独立普通账号，验证 LLM/provider/agent/meta profiles 的持久读回、激活/改名/删除、跨账号隔离、密钥列表脱敏、所有者按名称读取、更新和删除，以及旧 `/api/settings/mcp/:key` 三种写操作全部返回 404。Agent 配置先 materialize 再按 ID 激活。LLM 校验使用不可用的本机测试端点并断言错误，不对外部服务发送真实密钥。该专项是 HTTP 契约，不计入页面按钮通过数。
- 文件工作台的 [file-types](file-types.spec.ts) 上传真实 PNG、SVG 和浏览器生成的 PDF，以实际预览截图中已知色块确认渲染。Word DOCX、Excel XLSX、PowerPoint PPTX 分别验证格式提示，通用二进制验证回退，零字节文本验证空内容；8 个文件都经页面下载逐字节读回。历史二进制 Office 格式 DOC/XLS/PPT、用户本机外部 Office 应用和其他图像编码未逐格式测试。
- [登录空闲到期](../api-e2e/system.spec.ts) 在浏览器保留原会话 Cookie 的情况下，等待服务端配置的真实空闲时限，再核对 401、登录页面和返回地址。邮件链接有独立的有效期。
- [消息投递](delivery.spec.ts) 在服务端保存消息后丢弃 HTTP 回执，并隔离对应的 WebSocket 回显。首页和已有对话都验证重试后只有一次执行，再主动发送相同文本则产生第二轮。[并发与冷恢复](../api-e2e/message-delivery.spec.ts) 验证同 ID 并发、不同内容冲突和更换沙箱后的重放。
- [运行时错误卡](delivery.spec.ts) 在真实会话的 WebSocket 注入 `ACPAuthRequired` 帧，操作展开、收起、复制、关闭和重新认证入口。重新认证入口的断言止于模型设置页。代理上下文已测当前 schema 和请求返回 404 后刷新恢复，部署提供额外字段时的设置项组合仍有覆盖缺口。
- 名额竞争、调度队列和多 worker 状态竞争还由后端 PostgreSQL/Docker 集成测试覆盖；真实部署的浏览器测试只断言列出的系统行为。浏览器与操作系统的全组合、远端 Git 写操作、物理录音和外放需要单独验证。已移除的 `/btw`、`/model` 输入命令与首页渠道单选继续排除。
- 本表为路由与控件行为级盘点，不包含未注册路由的旧组件。特定控件的 Ctrl+K、键盘 Enter、触控宽度和鼠标测试不外推为每个控件所有输入方式均已通过。
