# OpenLiveHelper · 开源直播助手

一个**轻量、干净、解压即用**的 AI 直播基础助手。填个房间号就能把直播间弹幕念出来，收到礼物自动答谢，观众发「点歌 歌名」就放歌——全部在本机运行，配置不上云。

- 语言 / 运行时：Python 3.10+，界面是本地网页（浏览器打开 `127.0.0.1`，不联网也能用）
- 体积：Python 约 2000 行 + 前端约 900 行，打包后不到 10 MB，免安装
- 协议：MIT，可商用、可二次开发，**不含任何第三方项目代码**

![界面预览](docs/screenshot.png)

> 说明：本项目从零实现，没有拷贝或改写任何现有直播助手项目的代码。B 站弹幕协议依据官方网页端公开的长连接行为自行实现，抖音部分见下方「连接抖音直播间」。

---

## 下载

**最新正式版 v1.0.0** · Windows 64 位 · 免安装

[![下载 v1.0.0](https://img.shields.io/badge/Download-v1.0.0-2ea44f?style=for-the-badge&logo=github&logoColor=white)](https://github.com/JessicaDilraba/OpenLiveHelper-/releases/latest/download/OpenLiveHelper-Win64-Portable.zip)

| 版本 | 日期 | 大小 | 说明 | 下载 |
| --- | --- | --- | --- | --- |
| **v1.0.0** | 2026-12-09 | 9.9 MB | 首个正式版本，便携版免安装 | [OpenLiveHelper-Win64-Portable.zip](https://github.com/JessicaDilraba/OpenLiveHelper-/releases/download/v1.0.0/OpenLiveHelper-Win64-Portable.zip) |

直接下载上面的便携版压缩包，**解压后双击 `OpenLiveHelper.exe` 就能用**，不需要安装 Python，也不用装任何依赖。首次启动浏览器会自动打开控制台。

- 查看发行说明：[Releases · v1.0.0](https://github.com/JessicaDilraba/OpenLiveHelper-/releases/tag/v1.0.0)
- 想自己编译或二次开发：见下方「快速开始 · 方式二：源码运行」，源码完整保留在本仓库

---

## 功能一览

| 能力 | 说明 |
| --- | --- |
| 大模型接入 | OpenAI 兼容协议，内置通义千问 / OpenAI / 本地 Ollama / 自定义四套预设 |
| 免费语音 | 直接调用 Windows 自带语音（SAPI5），**不需要任何密钥、不需要联网**，可试听、可选音色、可调语速音量 |
| B 站弹幕 | 填房间号即连，支持弹幕、礼物、醒目留言、上舰，断线自动重连 |
| 抖音弹幕 | 本地中继模式（官方无个人可用接口），任意采集工具 POST 即可接入 |
| 三大玩法 | 弹幕语音播报、礼物答谢、点歌播放（本地曲库） |
| 模拟测试 | 内置模拟弹幕 + 手动发送，不开直播也能完整验证效果 |
| 配置管理 | 一键保存，配置写在 `data/config.json`，绿色便携 |
| 打包脚本 | `build_release.ps1` 一键产出 `OpenLiveHelper-Win64-Portable.zip` |

---

## 快速开始

### 方式一：便携版（推荐给只想用的人）

1. 下载 [OpenLiveHelper-Win64-Portable.zip](https://github.com/JessicaDilraba/OpenLiveHelper-/releases/download/v1.0.0/OpenLiveHelper-Win64-Portable.zip) 并解压
2. 双击 `OpenLiveHelper.exe`
3. 浏览器会自动打开控制台（默认 `http://127.0.0.1:8765/`），照着界面从上往下填即可

关闭黑色命令行窗口即退出程序。

### 方式二：源码运行（适合二次开发）

```powershell
git clone https://github.com/JessicaDilraba/OpenLiveHelper-.git OpenLiveHelper
cd OpenLiveHelper
python -m pip install -r requirements.txt
python main.py
```

可选参数：

```powershell
python main.py --port 8790      # 换端口
python main.py --no-browser     # 不自动打开浏览器
```

---

## 使用教程

### 1. 配置大模型

界面「2 · 大模型」区域，按你手头的资源选一套预设：

| 服务商 | Base URL | 模型示例 | API Key |
| --- | --- | --- | --- |
| 通义千问（DashScope 兼容模式） | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` / `qwen-turbo` | 阿里云百炼控制台申请，`sk-` 开头 |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` | OpenAI 平台申请 |
| 本地 Ollama | `http://127.0.0.1:11434/v1` | `qwen2.5:7b` | 留空即可 |
| 自定义 | 任意 OpenAI 兼容地址 | 自填 | 按服务要求 |

填完点「测试连接」，出现「连接成功」就说明通了。

「回复模式」有两种：

- **直接播报弹幕原文**：最省 Token、延迟最低，适合高弹幕量直播间
- **AI 生成一句回复**：把弹幕交给大模型生成一句 25 字内的口语回复再朗读，更有"AI 助播"的感觉

> 大模型是可选能力。不填也能正常播报弹幕、答谢礼物、放歌，只是不会"智能回复"。

### 2. 语音设置

默认使用 Windows 内置语音，**不用填任何密钥**：

- 「音色」里会自动列出系统已安装的语音，默认自动挑选中文音色（如 Microsoft Huihui）
- 想装更多音色：Windows 设置 → 时间和语言 → 语言和区域 → 添加语言 → 语音包
- 点「试听」立即验证；没声音时先看系统音量、输出设备和是否静音

### 3. 连接 B 站直播间

1. 打开直播间页面，地址形如 `https://live.bilibili.com/21452505`，`21452505` 就是房间号
2. 界面选「B 站」，填入房间号，点「一键开播」
3. 顶部状态变成「B 站接收中」即成功，主播未开播也能连上（此时无弹幕属正常）

不需要登录、不需要 Cookie。断线会自动重连（2 秒起，逐步退避到 60 秒）。

### 4. 连接抖音直播间

抖音官方没有对个人开发者开放"按房间号读弹幕"的公开接口，网页端弹幕需要签名参数（a_bogus / X-Bogus），签名一变就失效。为了保证项目**干净、稳定、可维护**，这里用中继方案：

1. 界面选「抖音」，填房间号（仅作标记），点「一键开播」
2. 任何能拿到抖音弹幕的工具，把消息 POST 到：

```
POST http://127.0.0.1:8765/api/relay/douyin
Content-Type: application/json

{"type":"danmaku","user":"小明","content":"主播好"}
{"type":"gift","user":"小红","gift":"小心心","num":3,"price":3}
```

3. 仓库自带示例脚本，可直接验证：

```powershell
python tools/douyin_relay_example.py --user 小明 --content "抖音来的弹幕"
python tools/douyin_relay_example.py --demo
```

字段都可省略，只有 `content`（弹幕）或 `gift`（礼物）是必需的；也兼容 `nickname` / `text` / `gift_name` 等常见写法。

### 5. 点歌

1. 把 mp3 / wav 放进程序目录的 `music` 文件夹（文件名即歌名，如 `夜曲.mp3`）
2. 观众发：`点歌 夜曲`
3. 助手语音播报「好的，XX 点的《夜曲》，这就放给你听」，随即播放

支持模糊匹配（`点歌 夜` 也能命中），找不到会语音提示。播放使用 Windows 自带 MCI，不需要装 ffmpeg 或播放器。

### 6. 播报规则

| 选项 | 作用 |
| --- | --- |
| 弹幕语音播报 | 总开关 |
| 礼物答谢 | 收到礼物 / 醒目留言时朗读答谢话术 |
| 点歌 | 识别"点歌 / 求歌 / 放歌 / 来一首" |
| 欢迎进场 | 有人进直播间时播报欢迎（人多时建议关闭） |
| 播报字数上限 | 超长弹幕自动截断，避免一口气念 200 字 |
| 最短间隔 / 每分钟上限 | 双向限流，防止弹幕刷屏把语音队列打爆 |
| 忽略关键词 | 命中就不播报，如"签到""打卡" |

### 7. 不开直播也能测

界面「5 · 模拟弹幕测试」：

- 点「开启模拟弹幕」：按设定间隔自动灌入随机弹幕、礼物、点歌请求
- 也可以手动输入昵称和内容，选「弹幕 / 礼物」直接发送

配合「运行日志」可以清楚看到：收到什么 → 播报了什么 → 是否被限流。

---

## 打包便携版

在项目根目录执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\build_release.ps1
```

脚本会：

1. 创建独立构建环境 `.venv-build`（不动你的全局 Python）
2. 安装 `requirements.txt` 与 PyInstaller
3. 以单目录模式打包（比单文件启动快、不会被反复解压）
4. 把 `README.md`、`LICENSE`、`music` 目录一起放进发布目录
5. 生成 **`OpenLiveHelper-Win64-Portable.zip`**

产物：

```
dist\OpenLiveHelper\               解压即用的程序目录
OpenLiveHelper-Win64-Portable.zip  最终便携包
```

> 想减小体积可加 `--exclude-module` 排除未用到的标准库；想做成单文件 exe，把 `--onedir` 换成 `--onefile` 即可（启动会慢 2~3 秒）。

---

## 目录结构

```
OpenLiveHelper/
├── main.py                     启动入口（起服务 + 打开浏览器）
├── app/
│   ├── config.py               配置默认值与读写（data/config.json）
│   ├── events.py               事件总线（日志/弹幕增量拉取）
│   ├── llm.py                  OpenAI 兼容大模型调用与预设
│   ├── tts.py                  系统语音（SAPI5 + PowerShell 兜底）
│   ├── player.py               点歌播放（Win32 MCI）
│   ├── engine.py               核心：播报 / 答谢 / 点歌 / 限流
│   ├── server.py               本地 HTTP 服务与 JSON 接口
│   └── sources/
│       ├── base.py             事件结构定义
│       ├── bilibili.py         B 站弹幕长连接
│       ├── douyin.py           抖音中继
│       └── simulator.py        模拟弹幕
├── ui/                         纯静态界面（HTML/CSS/JS，无 CDN）
├── docs/screenshot.png         界面预览
├── music/                      本地曲库
├── tools/douyin_relay_example.py
├── build_release.ps1
├── requirements.txt
├── LICENSE
└── README.md
```

---

## 常见问题

**没有声音？**
先点「试听」。仍无声时检查：系统音量与输出设备、是否被其他程序独占、`音色` 是否选到了不存在的项（选回"自动"再试）。极少数精简系统缺少语音组件，可在"设置 → 应用 → 可选功能"里安装"语音"相关组件。

**B 站提示连接异常？**
确认房间号是纯数字、网络可访问 `api.live.bilibili.com`；公司/校园网可能拦截 WebSocket，换网络再试。程序会自动重连，不需要手动操作。

**AI 回复没生效？**
检查是否把「回复模式」切到「AI 生成一句回复」，并确认 Base URL / 模型名 / Key 正确（先点「测试连接」）。调用失败时程序会自动回退成直接播报，不会中断直播。

**杀毒软件报毒？**
PyInstaller 打包的 exe 常被误判为风险程序。可加入信任，或用源码方式运行。

**会被平台封号吗？**
本程序只读取公开弹幕、只在本机播放语音，不对平台做任何写操作。但请遵守平台规则，不要用于刷屏、自动化骚扰或虚假互动。

**配置存在哪？**
`程序目录\data\config.json`。删掉整个文件夹即彻底卸载，不留残留。

---

## 隐私与合规

- 全部数据留在本机：配置在 `data/config.json`，弹幕只存在内存环形缓冲（最近 400 条）
- 只监听 `127.0.0.1`，同一局域网的其他设备也访问不到
- 只有你主动开启「AI 生成回复」时，才会把当条弹幕内容发往你自己配置的大模型接口
- 不内置、不下载任何歌曲、语音包、字体等第三方资源

---

## 开源协议

[MIT License](./LICENSE) © 2026 OpenLiveHelper Contributors

欢迎提 Issue / PR。二次开发时请保留版权声明即可。