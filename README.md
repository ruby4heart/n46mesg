# sakamichimsg（n46mesg）

乃木坂46 / 日向坂46 Message 的 Windows 桌面软件：把你订阅的消息、照片、视频和语音留在自己的
电脑上，和成员博客、官方新闻放在一起翻看，还能翻译、制图，把新消息推送到 QQ 和 Telegram。

粉丝自制的非官方软件，与两个团体及其运营方无关。只处理当前账号本来就有权查看的内容，不绕过订阅或
访问控制。

## 安装

需要 Windows 10 或 11（64 位），并已安装 Microsoft Edge 或 Google Chrome（只在登录账号时用到）。

| 文件 | 用法 | 数据保存在 |
| --- | --- | --- |
| `sakamichimsg-setup.exe` | 双击安装，桌面和开始菜单会出现图标，不需要管理员权限 | `%LOCALAPPDATA%\sakamichimsg` |
| `sakamichimsg-windows.zip` | 免安装版，解压后双击 `sakamichimsg.exe` | 程序所在目录 |

程序没有购买代码签名证书，第一次运行时 Windows 可能提示“已保护你的电脑”，点“更多信息 → 仍要运行”
即可。窗口内容由 Windows 自带的 WebView2 运行库绘制；缺少时程序会提示并打开微软官网的下载地址。

第一次打开时有三步引导：选团体、登录 Message 账号（在弹出的窗口里登录，登录完关掉那个窗口）、决定要自动接收什么。
没有账号也能跳过登录，只看博客和新闻。之后程序会自动保持登录、接收新内容。

### 在后台一直接收

安装版默认在登录 Windows 后自动在后台接收新消息，只有右下角一个托盘图标，不弹窗口。不需要时在
“设置 → 接收和提醒 → 开机后在后台接收”里关闭；免安装版也在这里打开。

关闭主窗口后程序同样留在托盘里继续接收，窗口占用的内存随即释放。没有窗口时后台以较低的优先级运行，让出
处理器给正在使用的程序，没有新消息就不写硬盘。右键托盘图标可以重新打开、立即检查更新或退出。

**升级**：安装版直接运行新的安装程序；免安装版用新文件覆盖原目录。卸载不会删除保存的消息和设置。

**备份和换电脑**：在“设置 → 程序 → 备份”把消息、博客、收藏、小图和设置存成一个 ZIP 文件，可以选择连同原图、视频和语音。
在另一台电脑（或另一份程序）里点“从备份恢复”，内容会加进去，那里已有的都保留。登录、API Key 和机器人的 Token
不会放进备份，恢复后重新连接一次即可；恢复前已经收到的博客也不会再转发一遍。

## 各个页面

左侧图标栏最上方切换乃木坂 / 日向坂，整个界面随之换色；最下方的圆点显示是否正在接收新消息。

- **首页**：最新的照片、未读成员、最近的消息和博客，接下来的日程和成员生日，以及往年的今天
- **消息**：保持官方 Message 的版式，按时间翻看，可切换双语、译文或原文，搜索、单条翻译；按日期查找、补抓历史等在右上角的“···”里
- **博客**：两个团体的成员博客，以官网的版式阅读译文或原文（见下文）
- **新闻**：官方新闻，以及从正文里认出来的日程（见下文）
- **回忆**：相册、日历、收藏、那年今天和足迹；右上角选一位成员，五页都只看这位成员（见下文）
- **制图**：文字、照片、视频、音频消息模板，导出 PNG；可从 Message 抓取、识别截图，或把博客排成长图
- **设置**：账号、接收和提醒、翻译、转发（Telegram 和 QQ）、程序。改了就生效，左边直接写着每一项现在的状态

外观可以选浅色、深色或跟随系统（“设置 → 程序”）。导出的图片不受影响，总是浅色。

点消息右上角的“···”，或在消息、成员和照片上点右键，可以收藏、复制、翻译、保存、标为已读等。窗口会记住上次的位置和大小。

| 按键 | 作用 |
| --- | --- |
| `Ctrl+K` | 查找：成员、日期、页面，或者消息里的一句话 |
| `Ctrl+1` … `Ctrl+7` | 首页、消息、博客、新闻、回忆、制图、设置 |
| `Ctrl+F` | 搜索当前成员的消息；在“回忆 → 日历”搜索所有成员；在“博客”“新闻”页搜索文章 |
| `←` `→` | 看图时上一张、下一张 |
| `F` / `空格` | 看图时收藏 / 开始或停止幻灯片 |
| `Esc` | 关闭大图、搜索或选择 |

### 博客和新闻

在引导里、“博客”“新闻”页或“设置 → 接收和提醒”里打开。第一次只把现有的文章收进来，不弹通知，也不转发。不登录账号、不设置翻译也能看。

- **博客**：按成员、未读、收藏或“我的成员”（有消息的成员）筛选，搜索标题和正文，照片点开后可以大图浏览。
  没有自动翻译的文章，打开后点“翻译成中文”单独翻译
- **以前的博客**：选一位成员，拉到列表最下面点“收进更早的博客”；或在右上角的“···”里选“收进我的成员以前的博客”，
  一次读完所有有消息的成员。RSS 服务器给多少就能收多少：目前乃木坂46 每人最近约 100 篇，日向坂46 每人约 20 篇
- **新闻**：按周边、媒体出演、演出活动、发行分类。标题或正文里提到你有消息的成员时，会显示头像。官网没有写类别时
  按标题判断，可能不准
- **成员生日**：现役成员的生日会排进首页的“接下来”和新闻的“日程”，有消息的成员生日当天还会弹出一次提醒。日期取自官网的
  成员资料（2026 年 12 月），之后加入的成员要等程序更新
- **日程**：从新闻正文里认出播出时间、抽选截止、发售日和公演日期，按先后排列，可以只看截止、我的成员或已设提醒的。点铃铛可以设桌面提醒；到时间时程序要
  在后台运行，错过的（一天半以内）会在下次启动时补上。日期由程序识别，重要的截止时间请以官网为准
- **照片**：默认给新文章的照片存一份小图；也可以改成只在线查看或保存原图。收藏的文章总会留一份小图，官网删掉后也能看

新文章也会出现在首页、“回忆”里的日历、收藏和那年今天，以及 `Ctrl+K` 查找里。

内容来自 [RSSHub](https://docs.rsshub.app/) 服务器。在“设置 → 接收和提醒 → 更多选项”里只填一个服务器地址，程序会自己拼出
四个来源；自己搭的服务器也可以写局域网地址，设了访问密钥的填在密钥一栏（用 DPAPI 加密保存）：

| 来源 | 路径 |
| --- | --- |
| 乃木坂46 博客 / 新闻 | `/nogizaka46/blog`、`/nogizaka46/news` |
| 日向坂46 博客 / 新闻 | `/hinatazaka46/blog`、`/hinatazaka46/news` |

点“试一下”会当场读一遍四个来源。换服务器以后，已经收到过的文章不会再通知或转发一次。每个来源可以分别
选择要不要接收、通知、翻译，以及转发到 Telegram 和 QQ。

### 回忆

- **相册**：所有照片、视频和语音，点开后大图浏览、播放
- **日历**：按日期看所有成员的消息，搜索全部成员，自动整理全部历史，选择要缓存的照片（见“整理全部消息”）
- **收藏**：把鼠标移到消息上，点右上角的心。收藏的照片会自动存一张小图，“清理小图”时也会留着；想要更清楚的，
  可以一次把它们都存成原图
- **那年今天**：往年同一天的消息。还没有满一年时，改看半年、3 个月和 1 个月前的今天
- **足迹**：发来过多少消息、每一天的多少、一天里的时间、最长连续天数和常用的表情，可以按成员和年份看，也可以
  做成一张图片保存。图片里只有统计数字、名字和头像，没有消息内容

### 查找、连播和提醒

- **查找**：名字用简体字或罗马字也能找到，例如“贺喜”“远藤”“kawasaki”；日期可以写 `2025-9-12`、`9月12日`、
  `2025年9月` 或“去年今天”
- **语音连播**：在相册的“语音”里点一条，或在语音消息的菜单里选“从这条开始连播”。换到别的页面也会继续播放，
  可以调速，也听键盘上的播放键
- **提醒**：在成员上点右键可以置顶，或只关掉这位成员的通知；“设置 → 接收和提醒”里可以设勿扰时段（按电脑的时间）。
  两者都只影响桌面通知，消息照常接收，也照常推送到 QQ 和 Telegram
- **桌面壁纸**：看照片时点左上角的显示器图标。竖着的照片会完整显示在柔化的背景上，不会切掉头；之后可以在同一处的
  右键菜单里换回原来的壁纸

### 整理全部消息

在“回忆 → 日历”里。用程序里已经登录的账号读取，不需要自己复制 Cookie。日期按日本时间计算。

- **查某一天**：在月历上点日期。这一天还没有存到电脑上时，会自动去官网查所有订阅成员当天的消息
- **自动整理**：点“开始整理”后，在后台按时间顺序读取全部订阅成员的历史消息，之后每 6 小时补一次新的。
  中途退出、断网或登录过期，下次从停下的地方继续
- **小缓存**：文字按月压缩保存，1 万条约 2 MB（逐条保存约占 41 MB，均为模拟数据实测）
- **照片由你选**：默认不缓存，看的时候临时从官网读取，关闭窗口后清掉。点“缓存照片”可以选某一天、整个月或
  全部日期，以及小图（长边 1280 像素，每张约 0.1–0.2 MB）或原图，也可以加上语音和视频；单条消息在右键菜单里选。
  “清理小图”只删除小图，不动文字和原文件

“接收新消息”仍然保存原文件，因为推送到 Telegram 和 QQ 时要用到。

其他能力：

- 登录一次后在 Token 到期前自动续期；Token 和后台翻译 API Key 用当前 Windows 用户的 DPAPI 加密保存
- 自动发现两个站点全部付费有效订阅，翻译并同步到全部 Telegram 目标
- 抓取内容、系统通知、Token 提醒和每日报告可分别发送到不同目标
- 每天北京时间 12:00 按成员汇总前 24 小时的文字、图片、视频、失败和重复数量
- 持久化游标、投递账本和失败队列：补抓、重启和重试不会重复投递，单条失败不阻塞后续消息
- 仅限指定管理员私聊的 Telegram Bot 按钮控制台
- 消息预览和 PNG 导出使用随附的开源 Noto Sans JP / SC 字体

## 从源码运行

需要 Python 3.10 或更高版本。

```powershell
py -3 -m pip install -r requirements.txt
```

```powershell
py -3 desktop.py
```

也可以双击 `start-sakamichimsg.bat`。不需要窗口时，可以只运行本地服务，再用浏览器打开
`http://127.0.0.1:5173`：

```powershell
py -3 server.py --watch --open
```

服务只监听 `127.0.0.1`，并拒绝其他网站发起的请求。打包版的运行日志在 `state/sakamichimsg.log`。

### 自行打包

在 Windows 上运行：

```powershell
.\build.ps1
```

生成 `dist\sakamichimsg-windows.zip`；电脑上装有 [NSIS 3](https://nsis.sourceforge.io/) 时还会生成
`dist\sakamichimsg-setup.exe`。推送到 GitHub 后，`Windows build` 工作流会自动运行测试并打包，可在
该次运行的 Artifacts 中下载。

### 从 Chrome 扩展版升级

1. 退出旧版程序，并在 `chrome://extensions/` 移除「sakamichimsg Token 助手」。
2. 用免安装版覆盖原目录，保留 `config.local.json`、`state` 和 `downloads`；或把这三项复制到 `%LOCALAPPDATA%\sakamichimsg` 后打开安装版。
3. 启动程序，在“设置 → 账号”中分别登录两个站点一次。
4. 以前保存在 Chrome 网页中的设置（翻译 API Key、Telegram 表单、排版选项）不会带到新窗口，
   需要重新填写一次；已写入 `config.local.json` 的后台设置不受影响。
5. 如果装过开机自启动，启动一次新版即可，程序会接管原来的启动项。

## 博客和新闻的后台处理

博客和新闻与 Message 后台共用同一个进程、Telegram Bot、内容频道和每日 12:00 报告。默认服务器为
`https://rsshub.yuk15n0w.asia`。

首次读到某个来源时，现有文章只收进来，不会重新发送。之后的新文章按“读取 → 中文翻译 → 保存照片 → 长图 → Telegram、QQ”
的顺序处理，每一步都可以关掉；长图默认不做，Telegram 收到的是文字和照片。文章、每个目标的投递状态、失败重试和状态不明
保护保存在 `state/blog-rss.sqlite3`；照片和长图保存到 `downloads/blog/日期/成员/文章ID/`。关闭窗口不影响后台运行。

在“制图 → 博客长图”中可以手动抓取 RSS、选择 OpenAI/Gemini/DeepSeek、修改译文和排版，并导出当前文章
或批量 PNG。自动后台默认复用 Message 后台已保存的翻译服务与 API Key，状态接口和
Telegram 控制台不会返回完整 Key。

## 预览字体

公开源码版使用随附的 Noto Sans JP 和 Noto Sans SC。遇到日文字体未覆盖的
简体字时，会继续回退到中文字体，避免译文显示为方框。
字体许可见 [OFL.txt](assets/fonts/nogizaka-message/OFL.txt)。

Blog RSS 后台生成 Telegram PNG 时使用随程序打包的 `NotoSansSC-VF.ttf`，
同时覆盖简体中文、日文假名和常用日文汉字，不依赖运行电脑另外安装字体。

## 从 Message 抓取到制图

1. 在“设置 → 账号”登录乃木坂46或日向坂46。登录不了时，可在同一页的“更多选项”里手动填写 Token。
2. 打开“制图 → 从 Message 抓取”，选择成员、起止时间和最多抓取数量。
   默认范围为当前时间前 24 小时至当前时间，最多抓取 10 条。
3. 如需翻译，先在“设置 → 翻译”填写 OpenAI 或 DeepSeek 的 API Key，点“保存并试一下”，再勾选「抓取后自动翻译正文」；
   也可以抓取后勾选部分消息，点击「翻译已勾选」。
4. 选择原文加译文、仅中文译文或仅日文原文。
5. 勾选消息，再选择「替换预览」或「追加到预览」；单独保存媒体时点击
「下载已勾选媒体 ZIP」。

默认情况下，翻译后的消息会按以下形式加入预览：

```text
日文原文

中文译文
```

首次使用时默认选择 DeepSeek、启用抓取后自动翻译，并让预览仅显示中文
译文；如果之前已经选择了 OpenAI 或 DeepSeek，则优先沿用该服务。Telegram
同步始终发送日文原文和中文译文。自动翻译会产生对应 API 费用，未配置 API Key
时会提示先填写。每次最多翻译 200 条有正文消息，请求会自动分批发送；没有正文
的纯图片或视频消息会跳过翻译。完成一次默认设置迁移后，后续手动修改会被保留。

连接成功后，两个站点的 Message Token 会分别使用 Windows DPAPI 加密保存到
`state/message-tokens.dpapi.json`。该文件只能由保存它的 Windows 用户在当前
机器上解密，不应提交到 Git 或随 ZIP 分享。手动填写的 Token 也只保存在这里；旧版留在窗口 `localStorage` 里的会在
第一次打开新版时清除。

媒体归档保存在：

```text
downloads/nogizaka/group-ID/
downloads/hinatazaka/group-ID/
```

其中包含 `messages.json`、`messages.csv`、成员资料、逐条元数据和媒体文件。
日历使用的压缩文字在同一目录的 `history/`，小图在 `small/`。收藏记录在 `state/favorites.json`。
「下载已勾选媒体 ZIP」只打包归档中的原始 `file` 图片或视频，不包含缩略图。
服务默认不会通过接口把消息标记为已读。

## 后台持续抓取

只想把新消息保存到电脑时，打开“设置 → 接收和提醒 → 成员消息”即可。需要自动翻译并转发到 Telegram：

1. 在“设置 → 翻译”里选择 DeepSeek 或 OpenAI，填写 API Key，点“保存并试一下”。程序会当场翻译一句话，成功了才保存。
2. 在“设置 → 转发 → Telegram”里粘贴机器人的 Token，选好发到哪里，点“连接”。

之后按以下链路持续运行：

```text
自动发现 paid/active 订阅 → 抓取新消息和媒体 → 翻译正文 → 发送到全部 Telegram 目标
```

程序每轮都会重新读取成员和订阅状态；新订阅会自动加入，取消或失效的订阅会
自动停止抓取。只处理当前账号本来就有权访问、且订阅类型为 `paid`、状态为
`active` 的成员，不会绕过订阅或访问控制。

也可以手动编辑配置：

1. 把 `config.local.example.json` 复制为 `config.local.json`。
2. 填写 Telegram Bot Token、一个或多个 Telegram 目标和 DeepSeek/OpenAI API Key。
   在“设置”里填写的 API Key 会用 DPAPI 加密，`config.local.json` 里只留一个标记。
3. `subscription_mode` 使用 `all_paid_active` 且 `group_ids` 留空时，自动监控该
   站点所有付费且订阅状态为 `active` 的成员；也可以填写指定分组 ID，例如
   `[56, 84]`。如需包含免费但有效的订阅，可改为 `all_active`。
4. 启动程序并分别登录乃木坂46和日向坂46账号。连接成功后 Token 会加密保存。
5. “设置 → 程序 → 运行状态”里可以查看后台、登录到期时间、错误和发送数量，也可以立即检查一次。

默认每 120 秒检查一次，首次运行回看 24 小时。处理顺序为：先重试到期的失败
记录，再抓取新消息、归档媒体、服务端翻译、向 Telegram 发送日文原文和中文
译文、保存游标。单条消息处理失败时会写入
`state/watch-failures.sqlite3`，不会阻塞同一成员之后的消息；系统会在 1 分钟和
5 分钟后自动重试，连续 3 次失败后停止自动重试并通知 Telegram。

“设置 → 转发 → Telegram → 发送记录”会显示失败阶段、尝试次数、错误和下次
重试时间，可手动立即重试或忽略。Telegram 发送超时、长文字只发送了一部分、
或远端可能已收到但本地未能确认时，记录会显示“不确定有没有收到”，不会盲目自动重发。
此时由你选择“已经收到了”，或在确认可能重复后再发一次。

每日报告统计前一日 12:00 至当日 12:00 的完整 24 小时，按站点和成员分别列出
文字、图片、视频、成功、失败与跳过重复数量，并发送到 `report_targets`。统计和
发送状态保存在 `state/operational-stats.sqlite3`，程序重启不会清零。同一成员、
消息和统计类型在同一报告周期只计一次。明确失败会按 1 分钟、5 分钟、30 分钟和
2 小时退避重试；发送结果不确定时停止自动重发，避免收到两份相同日报。

后台线程每次真正启动时会发送一条 Telegram 状态通知，但不会在每轮检查时重复
发送。Message Token 剩余不足 5 分钟时提醒一次；Token 失效后会通知对应站点已
暂停，并附上官网续期地址。提醒按每枚 Token 去重，捕获新 Token 后会重新计算
提醒周期。

开机自动接收使用当前用户的注册表启动项（`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`），登录
Windows 时运行 `sakamichimsg.exe --minimized`。1.3 以前创建的「启动」文件夹快捷方式会在第一次运行新版时
自动换成它；在任务管理器里禁用过的，程序不会擅自重新打开。

## QQ 机器人（通过 AstrBot）

新消息由 [AstrBot](https://github.com/AstrBotDevs/AstrBot) 登录的 QQ 官方机器人发到群聊或私聊：程序把消息
排进本机队列，随附的 AstrBot 插件来取，再交给机器人发送。程序本身不登录 QQ，也不保存机器人的密钥。

1. 在同一台电脑上安装 AstrBot（4.26 或更新），在它的“机器人”页面添加 QQ 官方机器人，扫码即可创建。
2. 在“设置 → 转发 → QQ”展开“怎么连接”，保存插件文件，再到 AstrBot 的插件页面选择从文件安装。
3. 群主或管理员把机器人加入群，并在群设置里允许机器人主动在群聊内发言。
4. 在群里 @机器人 发送 `/坂道 订阅`；私聊直接发送。
5. 回到“设置 → 转发 → QQ”，在出现的聊天旁点“允许”。之后可以随时用开关暂停。没有允许的聊天收不到任何内容。

| 指令 | 作用 |
| --- | --- |
| `/坂道 订阅` | 申请接收新消息，要在程序里允许 |
| `/坂道 最新 [成员名]` | 最新一条消息 |
| `/坂道 博客 [成员名]` | 最新一篇博客 |
| `/坂道 新闻 [成员名]` | 最近的官方新闻标题 |
| `/坂道 日程` | 两周内的播出、截止和演出 |
| `/坂道 状态` | 后台是否正常 |
| `/坂道 帮助` | 指令列表 |

- QQ 不允许官方机器人在 0:00–6:00 主动发消息，这段时间的消息会等到 6 点后再发；次数上限以 QQ 开放平台的规定
  为准。
- 电脑或 AstrBot 关着时消息留在队列里，24 小时内连上就补发，更早的不再发。结果不明确的发送不会自动重发，
  可以在记录里手动重试。
- 语音要转成 QQ 的格式，需要 AstrBot 所在的电脑装有 ffmpeg；没有时改为发送音频文件。
- AstrBot 装在 Docker 里时，把插件设置中的程序地址改为 `http://host.docker.internal:5173`。
- 消息只应发给自己或同样有权查看的人，请遵守官方的使用条款。

## Telegram Bot 同步

Telegram 同步由本机 `server.py` 调用官方 Bot API。文字会自动按 Telegram
长度限制拆分；已归档的照片和视频会从本地上传，不要求 Telegram 访问你的
`127.0.0.1` 地址。

配置：

1. 在 Telegram 中打开 `@BotFather`，使用 `/newbot` 创建机器人并取得 Bot Token。
2. 私聊同步时，先给新机器人发送 `/start`；群组或频道同步时，把机器人加入
   目标会话，频道中需要授予发消息权限。
3. 在“设置 → 转发 → Telegram”中粘贴 Bot Token，点“找一下”并选择会话；公开频道也可以直接填写 `@channelname`。
   频道与私聊需要同时接收时，用逗号分隔多个目标。
4. 点“连接”。程序先用 `getMe` 和 `getChat` 确认机器人和会话都能用，成功后才保存，不会发送消息。
5. 成员消息、成员博客和官方新闻可以分别开关。单独挑几条发送时，用“制图 → 从 Message 抓取”里的「同步已勾选到 Telegram」。

默认启用 Telegram 的内容保护，禁止客户端转发和保存同步内容。关掉“禁止再转发和保存”后，
后续新发送的内容将不再受此保护。每个目标的成功投递会记录在：

```text
state/telegram-deliveries.sqlite3
```

账本按“站点 + 成员分组 + 消息 ID + Telegram 目标”去重。重新补抓、重复点击同步、
程序重启，或多目标中的一个目标失败后重试时，已经成功的目标会被跳过，只补发
尚未成功的目标。添加新的 Telegram 目标后，同一消息仍可投递到这个新目标。
升级到本功能的首次启动会从现有 `state/watch-state.json` 迁移近期后台投递记录，
避免升级后把已发送消息再次推送。

在发送记录里点“允许再发一次”会删除指定目标的去重记录；下一次手动同步或后台补发时才会重新投递，不会立即发送。
对于不确定有没有收到的记录，建议先到 Telegram 核实。

Bot Token 保存在本机的 `config.local.json`，不会写入下载归档、日志或备份，也不会再显示在界面里；在“更改 → 断开”里删除。
旧版留在窗口 `localStorage` 里的 Token 会在下一次连接成功后清除。

也可以在数据目录创建不会提交到 Git 的 `config.local.json`：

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
    "enabled": true,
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
沿用 `notification_targets`，而 `notification_targets` 未填写时沿用 `targets`。在“设置 → 转发 → Telegram → 通知和日报”里
可以改通知的去处。因此可以让抓取内容只进群组、所有后台通知和日报只进个人私聊。
旧版单个 `chat_id` 配置仍然兼容。私聊目标必须先向 Bot 发送 `/start`，频道目标
则需要把 Bot 设为管理员并授予发布消息权限。

### 推送格式模板

“设置 → 转发 → Telegram → 消息格式”可以分别设置文字消息和图片/视频消息。
保存后，后台下一条新推送立即采用新格式，不需要重启程序。页面会实时使用示例
消息预览；“发一条试试”只发送到 `report_targets` 的第一个目标。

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
`/start`、`/panel` 或 `/status`，即可打开按钮菜单。“设置 → 转发 → Telegram → 用手机控制”
里会显示现在能不能用、要私聊哪个机器人。

控制台包括：

- 后台状态、启动、停止、立即检查和上次运行结果
- 乃木坂46与日向坂46 Token 状态、到期时间、剩余时间和官网入口
- Token 自动维护总开关、分站点开关、后台刷新和维护记录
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
控制台会停止连接并在界面上显示原因，不会擅自删除远端 Webhook。电脑关机、断网
或程序退出期间，按钮控制台无法响应。

同一个 Bot 也不能同时被两个程序调用 `getUpdates`。出现 HTTP 409 Conflict 时，
本程序会延长重试间隔，避免持续互相踢下线。可以停止另一个轮询程序，或者在“用手机控制”里
另外填写一个新建机器人的 Token；该 Token 只用于接收控制按钮，原来的
频道和私聊推送仍继续使用主 Bot。专用 Token 只写入本机 `config.local.json`，
状态接口只返回“是否已配置”，永远不会返回 Token 内容。

使用本地配置后，页面中的 Bot Token 可以留空。`/api/telegram/config` 只返回
是否已配置、Chat ID 和内容保护开关，不会把 Bot Token 返回给界面。

按官方云端 Bot API 限制，本工具以 10 MB 作为照片上传上限、50 MB 作为视频或
普通文件上传上限；一次最多同步 200 条消息。未归档媒体会提示重新勾选
「保存原始媒体到本地归档」后抓取。

## Message Token 自动维护

登录窗口使用电脑上已安装的 Google Chrome 或 Microsoft Edge，但配置目录是本程序专用的
`state/browser-profile`，与日常浏览器的登录、扩展和历史记录互不影响。

- **登录**：点击登录按钮后打开一个没有标签页和地址栏的登录窗口，不带调试端口或自动化参数，与平常用
  浏览器登录相同。登录成功后关闭该窗口。
- **读取 Token**：程序随后在后台以无界面方式打开 Message 官网，只读取发往
  `api.message.nogizaka46.com/v2/` 或 `api.message.hinatazaka46.com/v2/` 的
  `Authorization` 请求头。
- **续期**：根据 Token 到期时间提前 5–60 分钟重复上一步，不会弹出窗口。新 Token 先验证
  可见分组和有效期，成功后才用 Windows DPAPI 加密替换旧 Token，并立即唤醒后台补抓。
- **失败**：按 5、10、20、30 分钟退避重试，并通知 `token_expiry_warning_targets`。
  状态显示「需要重新登录」时，重新点击登录按钮即可。

程序不保存账号密码。`state/browser-profile` 中保存着登录状态，不要分享这个目录；退出程序后
删除它即可清除登录。需要指定浏览器时，在 `config.local.json` 中填写
`token_maintenance.browser_path`；更换浏览器后需要重新登录。

自动维护状态和操作接口如下，返回结果永不包含完整 Token：

```text
GET  /api/token-maintenance/status
POST /api/token-maintenance/config
POST /api/token-maintenance/login
POST /api/token-maintenance/refresh
```

## OCR / 翻译

“制图 → 识图翻译”支持两种 API 服务，Key 在“设置 → 翻译”中保存：

- OpenAI：支持截图 OCR、时间提取、原文识别和中文翻译
- DeepSeek：支持把已识别或手动粘贴的原文翻译成中文

OpenAI 流程会：

1. 读取你上传的截图
2. 在本机压缩成 JPEG
3. 调用 OpenAI Responses API
4. 输出识别时间、原文和中文翻译
5. 一键填入消息时间或消息内容框

DeepSeek 官方 API 当前按文本 Chat Completions 接口接入，本工具不会用 DeepSeek 直接识别图片。使用 DeepSeek 时，请先把日文原文粘贴到「原文」框，再点击翻译。

默认模型：

```text
OpenAI: gpt-5.4-mini
DeepSeek: deepseek-v4-pro
```

制图用的 API Key 会保存在程序窗口的 `localStorage`，不会写进仓库，也不会上传到 Cloudflare。请求会直接从程序窗口发送给所选 API 服务。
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
- 只在自己的非共享设备上登录或保存 Token
- 仅归档本人账号本来就有权查看的内容，不绕过订阅和访问控制
- 图片识别翻译会把上传的截图发送给 OpenAI API 处理
- API Key 本地保存只适合个人使用，不适合多人共用设备
- 如果要做公开多人使用版，建议改成 Cloudflare Worker / Pages Functions 代理，并把 Key 放进服务端环境变量

## 开发

主要文件：

```text
desktop.py              程序入口
background.py           后台进程：服务、托盘、通知和单实例
main_window.py          窗口进程，关闭即退出
autostart.py            开机自动启动
window_frame.py         无标题栏窗口与位置记忆（Windows）
server.py               本地服务与后台线程
browser_login.py        登录窗口和 Token 读取
token_maintenance.py    登录与自动续期调度
app_paths.py            程序文件与用户数据目录
nogizaka_downloader.py  Message API 与归档
library.py              读取归档：成员、消息、相册、未读和头像
history.py              按月压缩的历史消息
organizer.py            整理全部历史、按日查找、照片缓存
memories.py             收藏、那年今天、足迹统计
birthdays.py            成员生日
backup.py               备份与恢复
names.py                用简体字找日文名字（对照表 ui/kanji.json）
wallpaper.py            桌面壁纸
site_sources.py         博客和新闻的四个来源
blog_rss.py             读取 RSS、翻译、长图
articles.py             保存、搜索和转发文章
mentioned_dates.py      从新闻里认出日期
reminders.py            日程提醒
watcher.py              后台接收、翻译与推送
qq_bot.py               发往 QQ 的消息队列
astrbot-plugin/         AstrBot 插件
index.html              界面结构
ui/                     界面样式与脚本（app.js 浏览，days.js 日历，memories.js 回忆，site.js 博客和新闻，finder.js 查找，
                        player.js 语音连播，settings.js 设置，guide.js 首次引导，qq.js 转发到 QQ，tools.js 制图，
                        widgets.js 菜单、提示、日期选择等小部件）
blog-studio/            博客长图
packaging/              安装程序
sakamichimsg.spec       PyInstaller 打包配置
tests/
```

提交前建议至少检查：

```bash
python -m unittest discover -s tests -v
git status
```
