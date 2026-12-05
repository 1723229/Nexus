# 页面与业务操作覆盖

以 [当前路由配置](../src/routes.ts) 为入口。下表列出实际点击、观察或读回的业务行为。参数化会话、项目 ID 和相同控件在不同语言下的标签共用一行；标签页、子菜单、确认弹窗随其所属页面列出。原有 145 项是聊天、工作台、侧栏和语音的历史清单，不能作为整个平台功能的分母。

**怎样读这张表。** “页面”表示脚本实际通过界面触发并断言结果；“API 布置”表示通过 HTTP 建立前置状态，只有后面的界面动作计作页面覆盖；“故障注入”表示拦截了明确指定的请求、媒体设备或响应；“布局”表示只断言可见性、尺寸或文本换行。此文档是源码和测试的映射，某一部署的通过数以该部署的 Playwright 运行回执为准。

| 路由或页面 | 页面操作和结果断言 | 固定用例或步骤 | 边界 |
|---|---|---|---|
| `/login` | 注册、弱密码和重名验证、正常登录、无效旧密码被拒、退出后回到登录页；设备失效后提交受保护表单跳登录，同一标签换账号不显示旧项目 | [accounts](accounts.spec.ts) 的 registration rejects、signup、revoking one browser device；[sidebar](sidebar.spec.ts) 的 sign out | 其他设备撤销由 API 触发，页面上断言 401 后的用户体验 |
| `/reset-password` | 在真实链接输入新密码，重复提交被拒；旧密码不可用，新密码成功 | [accounts](accounts.spec.ts) 的 reset through the public page | 重放与缺失 token 场景已写入；长时间自然到期另计 |
| `/` | 默认首页、历史固定到自定义页、已退役目的回退；全局未找到页返回首页 | [home-launch](home-launch.spec.ts)、[navigation-and-project-edit](navigation-and-project-edit.spec.ts) | 旧首页偏好由测试预置 |
| `/conversations` | 发首条消息、草稿、文件选择/撤销、创建或上传失败后携附件重试；缺凭据时禁用发送并打开模型设置；选中已构建的沙箱，在会话中读回镜像特有内容 | [home-launch](home-launch.spec.ts)、[conversation-history](conversation-history.spec.ts)、[admin-settings](admin-settings.spec.ts) | 创建与上传失败、缺少模型凭据为受控响应；成功重试经过真实文件上传和模型读取 |
| 会话页 `/conversations/:conversationId`，消息与恢复 | 可见文字逐步增长、WebSocket delta、文件上传后真实读取、多轮、草稿刷新、长消息展开、失败消息重试一次入库/丢弃零入库、历史首屏与并发追加去重 | [conversation-history](conversation-history.spec.ts)、[recovery-controls](recovery-controls.spec.ts) | 搜索第一页的在途请求有人为延迟，追加与读取实际落盘；拒发消息用 422 注入 |
| 会话页，操控 ACP | 实际工具运行中断、发替代指令、play 恢复；切可用模型与思考强度并查引擎状态；顶栏停止后旧容器消失，以同一 ID 重开换容器 | [acp-lifecycle](acp-lifecycle.spec.ts) 的 interrupt、resume、select model、stop the runtime | 两渠道，需真实模型及能只读查询测试 daemon 的 Docker CLI |
| 会话页，活动与工作台 | 思考/工具详情、生成 Markdown/HTML、打印随机标记在终端读回、真实任务状态与压缩、用量、元数据、概览/右栏固定、空浏览器状态 | [conversation-controls](conversation-controls.spec.ts)、[workbench](workbench.spec.ts)、[sidebar](sidebar.spec.ts) 的 workspace menus | 实际输出断言与布局断言分别存在；任务工具依渠道选择 |
| 会话页，文件/Git/浏览器标签 | 打开树、刷新、发现配置、隐藏树、切回、查看 Markdown、源码/预览切换、快速标签关闭、下载/另开独立 HTML；读取 Git 已提交与未提交差异；实拍 PNG 字节与外部标签 URL 一致 | [conversation-controls](conversation-controls.spec.ts)、[recovery-controls](recovery-controls.spec.ts)、[workbench-data](workbench-data.spec.ts) | Git fixture 用已有公共 commit；截图需沙箱可访问固定地址测试夹具，见 [说明](acp-workbench.md)。真实远端 push/PR 不属于该验证 |
| 会话页，侧栏和菜单 | 单条、批量删除/取消；改名、归档/恢复、置顶/取消；标签增改删和筛选；选择项目创建、`@` 可见性、命令搜索与遮罩、布局/排序/年龄筛选；导出 Markdown/HTML/ZIP，Git 及快捷菜单填草稿 | [sidebar](sidebar.spec.ts)、[conversation-controls](conversation-controls.spec.ts)、[project-history-access](project-history-access.spec.ts) | 批量删除仅新建专用账号且删除前核对目标 ID；草稿菜单断言事件数未增加 |
| 会话页，麦克风和朗读 | 草稿追加、编辑及发送，真实 TTS 播放/续播、暂停/恢复、手机命中、刷新历史；无权限、录制失败、限流、坏音频、慢响应、切页、关闭能力 | [voice](voice.spec.ts) 的 live Chinese dictation、microphone permission、TTS retry | 真实模型服务与 Chromium 虚拟麦克风；故障用例明确注入。物理声学需人工 |
| `/conversations/:conversationId/panel` | 390px 下从聊天按钮进入独立面板路由，选终端、检查选中态，返回原会话和可编辑输入框 | [navigation-and-project-edit](navigation-and-project-edit.spec.ts) 的 on mobile | 其他各标签的业务读回见桌面套件 |
| `/customize` | 目录导航到 Skill/MCP，手机从各自页面返回后再进入，长文案不挤出视口 | [conversation-controls](conversation-controls.spec.ts) 的 command search；[visual-layout](visual-layout.spec.ts) | 长文案/主题是布局断言 |
| `/skills` | 全部/全局/个人筛选、创建、编辑、发布、启停、删除、文件替换、版本详情及回滚；普通用户/管理员约束，两个渠道验证用户优先与回退 | [extensions](extensions.spec.ts)、[extension-details](extension-details.spec.ts) | 部分第二域绑定经 API 布置；权限同时查响应与界面。外部目录走独立入口 |
| `/mcp` | 个人与全局定义 CRUD、开关和角色权限、同名绑定、刷新；真实 STDIO 调用；编辑器 HTTP 探测成功和连接失败 | [extensions](extensions.spec.ts)、[extension-details](extension-details.spec.ts) | 使用外部 Skill、HTTP 与 Bearer SSE 的 12 组发布资产见[目录套件](../catalog-e2e/README.md)，不计入默认命令的通过数 |
| `/projects` | 创建项目及可见性选项，从列表进入项目、申请加入、取消未发送申请、批准/拒绝后的读回 | [project-members](project-members.spec.ts)、[project-history-access](project-history-access.spec.ts) | 已提交申请的撤回通过 API；不能声称点击了撤回按钮 |
| `/projects/:projectId` | 编辑并取消/保存名称、描述、公开性，用第二账号看 listed/private 切换；申请处理、成员添加、变更角色、移除、最后维护者保护；删除取消/确认；关联新建/迁移对话、查看者只读及移出撤权 | [navigation-and-project-edit](navigation-and-project-edit.spec.ts)、[project-members](project-members.spec.ts)、[project-history-access](project-history-access.spec.ts) | 读写项目与成员的部分前置条件经 API 布置 |
| 项目详情，记忆文件 | 启用记忆、写入标记、在页面打开文件并比对内容；列表和文件读取各遇 503 时可点击重试 | [admin-settings](admin-settings.spec.ts) 的 personal settings；[recovery-controls](recovery-controls.spec.ts) 的 retry the failed project memory | 正常路径的文件由真实 API 上传；重试路径的错误与成功数据均为受控响应 |
| `/settings` / `/settings/llm` | 经导航进入默认 LLM 设置；双渠道保存个人凭据/地址/模型，新会话使用个人配置；移除确认/取消及回退 | [conversation-controls](conversation-controls.spec.ts)、[admin-settings](admin-settings.spec.ts) | 凭据从外部注入 |
| `/settings/agent-context` | 保存记忆开关、重开页面/创建会话读回实际引擎配置，检查项目记忆挂载；schema 请求返回 404 时显示提示，刷新后真实 schema 恢复并展示对应字段 | [admin-settings](admin-settings.spec.ts)、[context-schema](context-schema.spec.ts) | 404 为故障注入；字段覆盖以测试环境实际返回的 schema 为准 |
| `/settings/admin-models` | 管理员创建、编辑、凭据遮盖、启停、设默认，用实际模型回复确认；普通账号权限及窄屏布局 | [admin-settings](admin-settings.spec.ts) 的 manage a real platform model endpoint；[visual-layout](visual-layout.spec.ts) | 视觉用例只打开弹窗，真实保存和业务结果由前者验证 |
| `/settings/admin-sandbox` | 管理员创建和编辑，增加/移除构建文件，实际失败构建、看日志、修正重建；从首页启动并读出镜像标记。通过 Docker inspect 核对该会话容器的 CPU 1400m、内存 1800 MiB、PID 上限 490；设/取消默认、活引用保护及删除 | [admin-settings](admin-settings.spec.ts)、[visual-layout](visual-layout.spec.ts) | 检查运行容器的实际配置；资源耗尽时的行为另计 |
| `/automations` | 创建前校验 cron/时区、配置修改、暂停/重新启用、查看禁用原因、立即执行、失败回执、定时 tick 真正触发、打开结果会话、删除；在两渠道对话中盲查/创建/暂停 | [automations](automations.spec.ts)、[scheduled-chat](scheduled-chat.spec.ts) | 错过时间、夏令时、同 tick 竞争及工作进程中断等调度时钟边界另看后端测试；页面可点不等于已测试故障恢复 |
| 全局 `*` | 错误路径在应用外壳中展示未找到页，主页链接到可用的首页 | [navigation-and-project-edit](navigation-and-project-edit.spec.ts) | 与项目详情的“无权限或项目缺失”提示分别测试 |

## 仍需区分的覆盖边界

- [access](../api-e2e/access.spec.ts) 经真实 REST 接口核对账号、角色权限、API Key、限流、密码修改与撤销。[system](../api-e2e/system.spec.ts) 验证健康、就绪、OpenAPI、个人 Skill 改名和公开 MCP 保存前的工具发现。完整入口 `npm run test:e2e:all` 串行执行平台、API、12 个外部目录场景，各自出具结果。
- 个人偏好的底层 API 专项由 [preferences.spec.ts](../api-e2e/preferences.spec.ts) 执行。它创建两个独立普通账号，验证 LLM/provider/agent/meta profiles 的持久读回、激活/改名/删除、跨账号隔离、密钥列表脱敏、所有者按名称读取、更新和删除，以及旧 `/api/settings/mcp/:key` 三种写操作全部返回 404。Agent 配置先 materialize 再按 ID 激活。LLM 校验使用不可用的本机测试端点并断言错误，不对外部服务发送真实密钥。该专项是 HTTP 契约，不计入页面按钮通过数。
- 文件工作台的 [file-types](file-types.spec.ts) 上传真实 PNG、SVG 和浏览器生成的 PDF，以实际预览截图中已知色块确认渲染。Word DOCX、Excel XLSX、PowerPoint PPTX 分别验证格式提示，通用二进制验证回退，零字节文本验证空内容；8 个文件都经页面下载逐字节读回。历史二进制 Office 格式 DOC/XLS/PPT、用户本机外部 Office 应用和其他图像编码未逐格式测试。
- [登录空闲到期](../api-e2e/system.spec.ts) 在浏览器保留原会话 Cookie 的情况下，等待服务端配置的真实空闲时限，再核对 401、登录页面和返回地址。邮件链接有独立的有效期。
- [消息投递](delivery.spec.ts) 在服务端保存消息后丢弃 HTTP 回执，并隔离对应的 WebSocket 回显。首页和已有对话都验证重试后只有一次执行，再主动发送相同文本则产生第二轮。[并发与冷恢复](../api-e2e/message-delivery.spec.ts) 验证同 ID 并发、不同内容冲突和更换沙箱后的重放。
- [运行时错误卡](delivery.spec.ts) 在真实会话的 WebSocket 注入 `ACPAuthRequired` 帧，操作展开、收起、复制、关闭和重新认证入口。重新认证入口的断言止于模型设置页。代理上下文已测当前 schema 和请求返回 404 后刷新恢复，部署提供额外字段时的设置项组合仍有覆盖缺口。
- 队列、限额、多 worker 的系统行为、浏览器/操作系统的笛卡尔积、远端 Git 写操作、物理录音和外放分别需要额外环境。已移除的 `/btw`、`/model` 输入命令与首页渠道单选继续排除。
- 本表为路由与控件行为级盘点，不包含未注册路由的旧组件。特定控件的 Ctrl+K、键盘 Enter、触控宽度和鼠标测试不外推为每个控件所有输入方式均已通过。
