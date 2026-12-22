# n46mesg / sakamichimsg（实验版）

乃木坂46 / 日向坂46 Message 的本地归档、翻译、Telegram 同步和后台持续抓取实验版。
仅处理当前账号本来就有权查看的内容，不绕过订阅或访问控制。

## 功能

- 文字、照片、视频三种消息模板
- 自定义成员名、头像、时间
- 多条消息排序、编辑、删除
- 上传照片或视频封面
- 视频消息播放按钮和「此视频无音频」标记
- 一键导出 PNG
- 从乃木坂46或日向坂46 Message 网页接口导入本人有权查看的消息
- 按成员和时间范围抓取，勾选后替换或追加到排版
- 抓取后可选择 OpenAI 或 DeepSeek 自动翻译正文
- 导入预览可选择原文加译文、仅中文译文或仅日文原文
- 勾选消息后可把已归档原始图片和视频下载为 ZIP
- 把勾选消息或抓取结果同步到 Telegram Bot，支持文字、图片和视频
- Bearer Token 可选择保存在当前浏览器，并可随时删除
- 可通过配套 Chrome 扩展自动捕获本人官网请求中的 Bearer Token
- 可复用日常 Chrome 的唯一登录，到期前通过扩展后台获取、验证并替换 Token
- 消息预览和 PNG 导出使用随附的开源 Noto Sans JP / SC 字体
- 本地归档文字、照片、视频、缩略图和成员资料
- 网页关闭后仍可按固定间隔持续检查新消息
- 一键自动发现两个站点全部付费有效订阅，自动翻译并同步到全部 Telegram 目标
- Message Token 使用当前 Windows 用户的 DPAPI 加密保存
- 后台翻译 API Key 同样使用当前 Windows 用户的 DPAPI 加密保存，旧明文配置首次启动自动迁移
- 后台开始抓取时发送一次 Telegram 状态通知
- 抓取内容单独发送到群组；启动状态、Token 和失败告警等后台通知发送到指定私聊
- 网页管理抓取内容、系统通知、Token 提醒和每日报告四类 Telegram 分流目标
- 网页编辑 Telegram 文字与媒体推送模板，支持安全变量、条件区块和实时预览
- 仅限指定私聊管理员的 Telegram Bot 按钮控制台，可远程管理后台、Token 状态、日报和失败队列
- 每天北京时间 12:00 按成员汇总前 24 小时的文字、图片、视频、失败和重复数量
- 乃木坂46 Blog RSS 定时抓取，首次只建立历史基线，之后对新博客自动翻译、去重并发送
- Blog 正文和原图自动排成分页 PNG 相册，同时按日期、成员和文章保存完整本地留档
- 内置 Blog 排版工作台，保留当前文章与批量 PNG 导出、四种模板、成员应援色和排版参数
- Telegram Bot 按钮控制台可查看、启动、停止和立即检查 Blog RSS
- 持久化游标和 Telegram 投递账本，补抓、重启和失败重试时避免重复投递
- 持久化失败队列，单条消息失败不会阻塞同一成员的后续新消息
- 网页内可查看、立即重试或忽略失败，并管理 Telegram 去重与不确定投递记录
- 桌面端采用“获取与导入 / 示例图 / Telegram 同步与后台”三栏布局，左右栏独立滚动，窄窗口自动折叠
- 附带当前用户登录时自动启动的安装脚本；普通账户自动使用“启动”文件夹
- 图片 OCR + 日文转中文
- 从截图中提取消息时间并填入消息栏
- OpenAI / DeepSeek API Key 仅保存在当前浏览器本机

## 本地使用

需要 Windows 与 Python 3.10 或更高版本。首次从 GitHub 下载源码后，在项目目录执行：

```powershell
py -3 -m pip install -r requirements.txt
```

然后双击：

```text
start-sakamichimsg.bat
```

它会启动只监听 `127.0.0.1` 的本地 Python 服务并打开网页：

```text
http://127.0.0.1:5173
```

也可以在 PowerShell 中启动：

```powershell
python .\server.py --watch --open
```

直接从源码运行时需安装 `Pillow`；直接打开 `index.html` 时，原有 Message 排版、PNG 导出和 OCR 功能仍可
使用，但 Message 导入与 Blog 后台功能会停用。

## 乃木坂46 Blog RSS

管理页右栏的「乃木坂46 Blog RSS」与 Message 后台共用同一个进程、Telegram Bot、
内容频道和每日 12:00 报告。默认 RSS 为：

```text
https://rsshub.yuk15n0w.asia/nogizaka46/blog
```

首次启用会把当前 RSS 内容记为历史基线，不会把所有旧文章重新发送。之后的新文章按
“RSS 抓取 → 中文翻译 → 原图归档 → 分页 PNG → Telegram 相册”的顺序处理。文章 ID、
目标投递状态、失败重试和状态不明保护保存在 `state/blog-rss.sqlite3`；排版文件保存到
`downloads/blog/日期/成员/文章ID/`。网页关闭不影响后台运行。

点击管理页的「打开 Blog 排版与 PNG 工作台」，或访问：

```text
http://127.0.0.1:5173/blog-studio/
```

可以继续手动抓取 RSS、选择 OpenAI/Gemini/DeepSeek、修改译文和排版，并导出当前文章
或批量 PNG。自动后台默认复用 Message 后台已保存的翻译服务与 API Key，状态接口和
Telegram 控制台不会返回完整 Key。

## 预览字体

公开源码版使用随附的 Noto Sans JP 和 Noto Sans SC。遇到日文字体未覆盖的
简体字时，会继续回退到中文字体，避免译文显示为方框。控制面板仍使用系统界面字体。
字体许可见 [OFL.txt](assets/fonts/nogizaka-message/OFL.txt)。

Blog RSS 后台生成 Telegram PNG 时使用随程序打包的 `NotoSansSC-VF.ttf`，
同时覆盖简体中文、日文假名和常用日文汉字，不依赖运行电脑另外安装字体。

## Message 导入

1. 选择乃木坂46或日向坂46站点。
2. 从浏览器开发者工具的对应 Message API 请求中复制最新
   `authorization: Bearer ...`。
3. 只把 `Bearer` 后面的 Token 粘贴到页面，点击「连接账号」。需要跨重启
   使用时，可勾选「在当前浏览器保存 Token」。
4. 选择成员、起止时间和最多抓取数量。
   页面默认范围为当前时间前 24 小时至当前时间，最多抓取 10 条。
5. 如需翻译，在导入区选择 OpenAI 或 DeepSeek；API Key 使用下方
   「图片识别翻译」中保存在浏览器里的对应设置。
6. 可勾选「抓取后自动翻译正文」，再点击「抓取消息」。
7. 也可以抓取后勾选部分消息，点击「翻译已勾选」。
8. 在「预览文字」中选择原文加译文、仅中文译文或仅日文原文。
9. 勾选消息，再选择「替换预览」或「追加到预览」。
10. 需要单独保存媒体时，点击「下载已勾选媒体 ZIP」。

默认情况下，翻译后的消息会按以下形式加入预览：

```text
日文原文

中文译文
```

首次使用时默认选择 DeepSeek、启用抓取后自动翻译，并让网页预览仅显示中文
译文；如果浏览器中已经选择了 OpenAI 或 DeepSeek，则优先沿用该服务。Telegram
同步始终发送日文原文和中文译文。自动翻译会产生对应 API 费用，未配置 API Key
时会提示先填写。每次最多翻译 200 条有正文消息，请求会自动分批发送；没有正文
的纯图片或视频消息会跳过翻译。完成一次默认设置迁移后，后续手动修改会被保留。

连接成功后，两个站点的 Message Token 会分别使用 Windows DPAPI 加密保存到
`state/message-tokens.dpapi.json`。该文件只能由保存它的 Windows 用户在当前
机器上解密，不应提交到 Git 或随 ZIP 分享。网页中的「保存 Token」选项只控制
浏览器 `localStorage`；后台加密保险库用于开机持续抓取。

媒体归档保存在：

```text
downloads/nogizaka/group-ID/
downloads/hinatazaka/group-ID/
```

其中包含 `messages.json`、`messages.csv`、成员资料、逐条元数据和媒体文件。
「下载已勾选媒体 ZIP」只打包归档中的原始 `file` 图片或视频，不包含缩略图。
服务默认不会通过接口把消息标记为已读。

## 后台持续抓取

推荐的一键启用方式：

1. 在「Telegram Bot 同步」中填写 Bot Token，以及频道、私聊等一个或多个目标，
   点击「测试连接」。
2. 在「图片识别翻译」中保存 DeepSeek 或 OpenAI API Key，并在 Message 导入区
   选择对应翻译服务。
3. 分别连接乃木坂46和日向坂46账号，让 Token 使用 Windows DPAPI 加密保存。
4. 点击「一键启用全部付费订阅自动同步」。程序会把所需后台设置写入本机
   `config.local.json`，立即启动监控，并按以下链路持续运行：

```text
自动发现 paid/active 订阅 → 抓取新消息和媒体 → 翻译正文 → 发送到全部 Telegram 目标
```

程序每轮都会重新读取成员和订阅状态；新订阅会自动加入，取消或失效的订阅会
自动停止抓取。只处理当前账号本来就有权访问、且订阅类型为 `paid`、状态为
`active` 的成员，不会绕过订阅或访问控制。

也可以手动编辑配置：

1. 把 `config.local.example.json` 复制为 `config.local.json`。
2. 填写 Telegram Bot Token、一个或多个 Telegram 目标和 DeepSeek/OpenAI API Key。
   也可以先在网页的「图片识别翻译」保存 Key，再点击「将当前翻译设置用于后台」。
   该操作会把 Key 写入仅保存在本机且被 Git 忽略的 `config.local.json`。
3. `subscription_mode` 使用 `all_paid_active` 且 `group_ids` 留空时，自动监控该
   站点所有付费且订阅状态为 `active` 的成员；也可以填写指定分组 ID，例如
   `[56, 84]`。如需包含免费但有效的订阅，可改为 `all_active`。
4. 启动 `start-sakamichimsg.bat`，分别连接乃木坂46和日向坂46账号，或使用
   Chrome 扩展捕获 Token。连接成功后 Token 会加密保存。
5. 网页的「后台持续抓取」区域会显示线程、Token、到期时间、错误和发送数量。

默认每 120 秒检查一次，首次运行回看 24 小时。处理顺序为：先重试到期的失败
记录，再抓取新消息、归档媒体、服务端翻译、向 Telegram 发送日文原文和中文
译文、保存游标。单条消息处理失败时会写入
`state/watch-failures.sqlite3`，不会阻塞同一成员之后的消息；系统会在 1 分钟和
5 分钟后自动重试，连续 3 次失败后停止自动重试并通知 Telegram。

网页的「失败队列与 Telegram 投递记录」会显示失败阶段、尝试次数、错误和下次
重试时间，可手动立即重试或忽略。Telegram 发送超时、长文字只发送了一部分、
或远端可能已收到但本地未能确认时，记录会进入「状态不明」，不会盲目自动重发。
此时必须人工选择「视为已发送」或在确认可能重复后强制允许重发。

每日报告统计前一日 12:00 至当日 12:00 的完整 24 小时，按站点和成员分别列出
文字、图片、视频、成功、失败与跳过重复数量，并发送到 `report_targets`。统计和
发送状态保存在 `state/operational-stats.sqlite3`，程序重启不会清零。同一成员、
消息和统计类型在同一报告周期只计一次。明确失败会按 1 分钟、5 分钟、30 分钟和
2 小时退避重试；发送结果不确定时停止自动重发，避免收到两份相同日报。

后台线程每次真正启动时会发送一条 Telegram 状态通知，但不会在每轮检查时重复
发送。Message Token 剩余不足 5 分钟时提醒一次；Token 失效后会通知对应站点已
暂停，并附上官网续期地址。提醒按每枚 Token 去重，捕获新 Token 后会重新计算
提醒周期。

安装开机任务：

```text
install-startup-task.bat
```

任务在当前 Windows 用户登录时运行 `sakamichimsg.exe --watch`，失败后最多重启
5 次。它不会在安装包构建时自动注册。卸载时运行 `uninstall-startup-task.bat`。
没有启用 Token 自动维护时，后台运行期间不需要保持浏览器窗口。启用自动维护后，
程序复用日常 Chrome 中唯一的 Message 登录：Chrome 启动时检查一次，到期前由扩展
打开不激活的临时标签页刷新。Chrome 完全关闭时暂停，下次启动后自动补查。

## Telegram Bot 同步

Telegram 同步由本机 `server.py` 调用官方 Bot API。文字会自动按 Telegram
长度限制拆分；已归档的照片和视频会从本地上传，不要求 Telegram 访问你的
`127.0.0.1` 地址。

配置：

1. 在 Telegram 中打开 `@BotFather`，使用 `/newbot` 创建机器人并取得 Bot Token。
2. 私聊同步时，先给新机器人发送 `/start`；群组或频道同步时，把机器人加入
   目标会话，频道中需要授予发消息权限。
3. 在页面的「Telegram Bot 同步」中填写 Bot Token。
4. 点击「读取最近会话」，从 Chat ID 输入框中选择目标；公开频道也可以直接
   填写 `@channelname`。频道与私聊需要同时接收时，用逗号分隔多个目标。
5. 点击「测试连接」。测试只调用 `getMe` 和 `getChat`，不会发送消息。
6. 抓取消息后勾选需要的内容，点击「同步已勾选到 Telegram」；也可以启用
   「抓取并完成翻译后自动同步」。

默认启用 Telegram 的内容保护，禁止客户端转发和保存同步内容。取消勾选后，
后续新发送的内容将不再受此保护。每个目标的成功投递会记录在：

```text
state/telegram-deliveries.sqlite3
```

账本按“站点 + 成员分组 + 消息 ID + Telegram 目标”去重。重新补抓、重复点击同步、
程序重启，或多目标中的一个目标失败后重试时，已经成功的目标会被跳过，只补发
尚未成功的目标。添加新的 Telegram 目标后，同一消息仍可投递到这个新目标。
升级到本功能的首次启动会从现有 `state/watch-state.json` 迁移近期后台投递记录，
避免升级后把已发送消息再次推送。

在网页的投递记录中点击「允许重新发送」会删除指定目标的去重记录；下一次手动
同步或后台补发时才会重新投递。这个操作不会立即发送。对于「状态不明」的记录，
建议先到 Telegram 核实：已经收到就选择「视为已发送」，确认未收到或接受重复
风险时才选择「强制允许重发」。

Bot Token 默认只存在当前页面内存中。只有主动勾选「在当前浏览器保存」时，
它才会与 Chat ID 一起写入当前浏览器 `localStorage`；点击「删除配置」可以清除。
本地服务不会把 Bot Token 写入项目文件、下载归档或日志。

也可以在程序目录创建不会提交到 Git 的 `config.local.json`：

```json
{
  "telegram": {
    "bot_token": "在这里填写 Bot Token",
    "targets": [
      {"name": "群组", "chat_id": "@example_channel", "enabled": true}
    ],
    "notification_targets": ["123456789"],
    "token_expiry_warning_targets": ["123456789"],
    "report_targets": ["123456789"],
    "protect_content": true
  },
  "token_maintenance": {
    "enabled": false,
    "refresh_before_minutes": 15,
    "notify_success": true,
    "services": {
      "nogizaka": {"enabled": true},
      "hinatazaka": {"enabled": true}
    }
  },
  "watch": {
    "daily_report": {
      "enabled": true,
      "hour": 12,
      "minute": 0,
      "timezone": "Asia/Shanghai",
      "window": "previous_24_hours"
    }
  }
}
```

`targets` 是抓取消息、图片、视频和翻译内容的投递目标；`enabled: false` 可暂时停用。
`notification_targets` 接收启动状态、Token 已过期/失效、失败告警等后台通知。
`token_expiry_warning_targets` 可以单独指定“Token 即将到期”提醒；未填写时沿用
`notification_targets`。`report_targets` 接收每天中午 12 点的运行报告；未填写时也
沿用 `notification_targets`。因此可以让抓取内容只进群组、所有后台通知和日报只进个人私聊。
旧版单个 `chat_id` 配置仍然兼容。私聊目标必须先向 Bot 发送 `/start`，频道目标
则需要把 Bot 设为管理员并授予发布消息权限。

### 推送格式模板

管理页右栏的「Telegram 推送格式模板」可以分别设置文字消息和图片/视频消息。
保存后，后台下一条新推送立即采用新格式，不需要重启程序。页面会实时使用示例
消息预览；「发送测试到个人目标」只发送到 `report_targets` 的第一个目标，并且发送
前会再次确认。

可用变量：`{member_name}`、`{published_at}`、`{translated_text}`、
`{original_text}`、`{message_type}`、`{service_name}`、`{media_count}`、
`{message_id}`。条件区块写法例如：

```text
{{#translation}}中文：{translated_text}{{/translation}}
{{#original}}原文：{original_text}{{/original}}
{{#timestamp}}时间：{published_at}{{/timestamp}}
{{#media}}类型：{message_type}{{/media}}
```

条件区块只会在对应内容存在时显示，不能嵌套。模板不会执行 JavaScript、Python
或 HTML，未知变量和未闭合区块会在预览或保存时直接提示错误。

### Telegram Bot 按钮控制台

后台程序启动后会同时启动 Bot 长轮询控制线程。在配置的管理员私聊中发送
`/start`、`/panel` 或 `/status`，即可打开按钮菜单。网页可以在右栏的
「Telegram Bot 按钮控制台」查看连接、管理员、最近轮询和审计状态。

控制台包括：

- 后台状态、启动、停止、立即检查和上次运行结果
- 乃木坂46与日向坂46 Token 状态、到期时间、剩余时间和官网入口
- Token 自动维护总开关、分站点开关、当前 Chrome 扩展状态、后台刷新和维护记录
- 当前日报周期总计与按成员分页统计，以及安全的到期日报补发
- 失败队列分页、详情、立即重试、忽略、视为已发送和确认后强制重发
- Telegram 四类分流状态、内容保护开关、模板开关、预览与个人目标测试
- 程序版本、Bot 连接、审计计数、数据库健康检查和最近错误

以下为管理员配置示例。请将 `admin_chat_ids` 改成自己的 Telegram 私聊数字 ID；
未配置有效管理员时，控制台不会开启。

```json
{
  "telegram": {
    "bot_console": {
      "enabled": true,
      "bot_token": "",
      "admin_chat_ids": ["123456789"],
      "poll_timeout_seconds": 20
    }
  }
}
```

每次更新都同时检查发送者 ID、私聊 Chat ID 和会话类型；三者必须匹配管理员
白名单。群组、频道和其他用户不会获得控制面板。停止监控、忽略失败、状态不明
投递处理、内容保护和模板测试均使用 90 秒一次性确认按钮。更新游标和操作审计
保存在 `state/telegram-console.sqlite3`，重启后不会重新执行已经处理的旧按钮。
控制台永不显示或接收 Bot Token、Message Token 与翻译 API Key，也不提供任意
命令执行、文件浏览、关机或删除归档功能。

同一个 Bot 不能同时使用 Webhook 和本地 `getUpdates` 长轮询；检测到 Webhook 时
控制台会停止连接并在网页显示原因，不会擅自删除远端 Webhook。电脑关机、断网
或程序退出期间，按钮控制台无法响应。

同一个 Bot 也不能同时被两个程序调用 `getUpdates`。出现 HTTP 409 Conflict 时，
本程序会延长重试间隔，避免持续互相踢下线。可以停止另一个轮询程序，或者在网页
填写一个新建的「控制台专用 Bot Token」；该 Token 只用于接收控制按钮，原来的
频道和私聊推送仍继续使用主 Bot。专用 Token 只写入本机 `config.local.json`，
状态接口只返回“是否已配置”，永远不会返回 Token 内容。

使用本地配置后，页面中的 Bot Token 可以留空。`/api/telegram/config` 只返回
是否已配置、Chat ID 和内容保护开关，不会把 Bot Token 返回给网页。

按官方云端 Bot API 限制，本工具以 10 MB 作为照片上传上限、50 MB 作为视频或
普通文件上传上限；一次最多同步 200 条消息。未归档媒体会提示重新勾选
「保存原始媒体到本地归档」后抓取。

## Message Token 自动维护

管理页右栏的「Message Token 自动维护」使用日常 Chrome 扩展模式，不再创建独立
浏览器配置，也不会启动第二个 Chrome。首次使用时，在日常 Chrome 加载：

```text
E:\n46msg\sakamichimsg\chrome-extension
```

从管理页复制「当前 Chrome 扩展持久配对码」，粘贴到 v1.3.0 扩展并点击「保存并
启用」。配对码保存在 `state/extension-pairing.json`，服务重启后继续有效；它不是
Message Token。扩展不保存完整 Token，只保存本地连接设置和 Token 的 SHA-256
指纹。程序不保存账号密码或 Cookie。

启用总开关后，本地服务根据 JWT 到期时间提前 5–60 分钟排队。扩展每分钟检查一次，
使用当前 Chrome 会话打开不激活的 Message 临时标签页，监听两个白名单 API 域名的
Authorization 请求，完成后关闭标签页。用户平时手动打开或刷新 Message 时也会自动
捕获。捕获的新 Token 会先验证可见分组和有效期；验证成功后才使用 Windows DPAPI
替换旧 Token，并立即唤醒后台补抓。

自动刷新失败会按 5、10、20、30 分钟退避重试，并发送到
`token_expiry_warning_targets`。后台标签页不会成为活动页或抢占窗口焦点。Chrome
关闭、电脑关机或登录失效期间无法刷新；下次打开 Chrome 后会立即补查。官网登录
要求验证码、二次验证或会话已失效时仍需要本人处理。

自动维护状态和最近记录可从以下入口查看，返回结果永不包含完整 Token：

```text
GET  /api/token-maintenance/status
POST /api/token-maintenance/config
POST /api/token-maintenance/refresh
POST /api/extension/maintenance/poll
POST /api/extension/maintenance/failure
```

手工粘贴 Token 的流程继续保留，作为扩展不可用时的兜底。

## Chrome 扩展自动获取 Token

项目中的 `chrome-extension/` 是一个 Manifest V3 扩展，复用当前 Chrome 的登录
自动维护 Token。它不会生成、破解或提升 Token 权限。

安装：

1. 在 Chrome 打开 `chrome://extensions/`。
2. 开启右上角「开发者模式」。
3. 点击「加载已解压的扩展程序」。
4. 选择本项目的 `chrome-extension` 文件夹。

使用：

1. 启动本地服务并打开 `http://127.0.0.1:5173`。
2. 在 Message 导入区复制「当前 Chrome 扩展持久配对码」。
3. 点击浏览器工具栏中的「sakamichimsg Token 助手」。
4. 粘贴配对码，点击「保存并启用」。
5. 在这个日常 Chrome 登录乃木坂46和日向坂46 Message。
6. 扩展会在 Chrome 启动、Token 到期前和手动访问 Message 时自动捕获；无需再次
   点击扩展，也不会显示 DevTools 调试提示。

安全边界：

- 扩展只监听乃木坂46和日向坂46 Message 的白名单 API 请求。
- 只接受对应 `api.message.*.com/v2/` 请求中的 Bearer Token，并把站点标识
  一同发送给本地服务。
- Token 不写入 `chrome.storage`，也不显示在扩展界面；本地服务使用 DPAPI 加密保存。
- 只允许发送到 `127.0.0.1` 或 `localhost` 的 HTTP 服务。
- 本地服务验证持久随机配对码和 `chrome-extension://` 来源。
- 配对码不是 Message Token；需要撤销时可删除扩展并重新生成本地状态。

## OCR / 翻译

页面内的「图片识别翻译」功能支持两种 API 服务：

- OpenAI：支持截图 OCR、时间提取、原文识别和中文翻译
- DeepSeek：支持把已识别或手动粘贴的原文翻译成中文

OpenAI 流程会：

1. 读取你上传的截图
2. 在浏览器中压缩成 JPEG
3. 调用 OpenAI Responses API
4. 输出识别时间、原文和中文翻译
5. 一键填入消息时间或消息内容框

DeepSeek 官方 API 当前按文本 Chat Completions 接口接入，本工具不会用 DeepSeek 直接识别图片。使用 DeepSeek 时，请先把日文原文粘贴到「原文」框，再点击翻译。

默认模型：

```text
OpenAI: gpt-5.4-mini
DeepSeek: deepseek-v4-pro
```

API Key 会保存在浏览器 `localStorage`，不会写进仓库，也不会上传到 Cloudflare。请求会直接从你的浏览器发送给所选 API 服务。
Message 批量翻译也复用这些 API Key 和模型设置，不会把第三方 API Key
发送给本地 `server.py`。

请不要把 API Key 写进 `index.html`，也不要提交到 GitHub。

## Cloudflare Pages 部署

排版和 OCR 部分仍是纯静态网页，可以直接部署到 Cloudflare Pages。
本地 Message 导入、后台持续抓取和 Telegram 同步依赖 `server.py`，不会在 Cloudflare Pages
上运行。

推荐配置：

```text
Framework preset: None / Static HTML
Build command: exit 0
Build output directory: /
Root directory: /
Production branch: main
```

部署后访问 `*.pages.dev` 即可。

## 隐私提醒

- 不要把真实付费消息、偶像照片、视频封面提交到仓库
- 不要提交 `downloads` 归档目录或 Bearer Token
- 不要把 Telegram Bot Token 写入源码或提交到仓库
- 只在自己的非共享设备上启用 Token 浏览器保存
- 仅归档本人账号本来就有权查看的内容，不绕过订阅和访问控制
- 图片识别翻译会把上传的截图发送给 OpenAI API 处理
- API Key 本地保存只适合个人使用，不适合多人共用设备
- 如果要做公开多人使用版，建议改成 Cloudflare Worker / Pages Functions 代理，并把 Key 放进服务端环境变量

## 开发

主要文件：

```text
index.html
server.py
token_maintenance.py
nogizaka_downloader.py
chrome-extension/
tests/
```

提交前建议至少检查：

```bash
python -m unittest discover -s tests -v
node --check chrome-extension/service-worker.js
git status
```
