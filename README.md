# agent-toolbox

一套在高频使用 AI Coding Agent（Claude Code、Antigravity、Codex 等）过程中沉淀下来的**单文件、确定性本地 CLI 工具箱**。

> 日常开发与多媒体/文档处理工作流中沉淀下来的个人 CLI 工具集，优先保证单文件可读、零常驻进程、对 LLM 上下文友好。

---

## 为什么做这套工具（设计原则）

1. **Rule of Two（重复两次即沉淀）**：固定的、重复出现的操作先用本机确定性命令，而不是让 Agent 每次现场在 `/tmp` 里重拼一遍 40 行 `ffmpeg` / `openpyxl` / `.jsonl` 解析脚本。
2. **Token-Aware Output（面向上下文窗口设计输出）**：
   - 看视频不逐张 `Read` 几十帧单图，而是拼成带时间码和帧号的 **1 张总览图**；
   - 翻聊天记录默认只扫正文、折叠分叉重复、长工具输出围绕命中位置居中截断，并直接打印下一步下钻命令；
   - 读超长文档默认设上限并按节/页汇总未展示字数，明确告诉调用方怎么缩小范围。
3. **Single-File & Zero-Daemon（单文件、无后台服务）**：每个工具就是一个独立的 Python 脚本（480–1100 行），不维护后台索引守护进程，也不绑死特定生态，打开源码即可看清全部细节。

---

## 工具一览与 Before / After

| 工具 | 职责 | 没工具前（常见痛点） | 有工具后（确定性替代） |
| :--- | :--- | :--- | :--- |
| **`bin/sess`** | 跨 Agent 会话检索与回溯（Claude Code / Antigravity / Codex） | 翻原始 `.jsonl` 被海量 `<system-reminder>`、分叉重复与工具日志淹没，极耗 token | `sess grep` 自动去噪+折叠分叉+给出 `sess show -g` 下钻命令，两步定位上下文 |
| **`bin/peek`** | 统一多模态只读查看（图片 / 视频 / PDF / Office / 响度） | 每次现写 `sips`/`ffmpeg`/`pdftotext`/`openpyxl`，或连续 `Read` 几十张单帧 | 一条 `peek sheet` / `peek text` / `peek grep` / `peek loud` 搞定，并带边界告警 |
| **`bin/vkit`** | 确定性音视频处理（探测、帧准确剪辑、提取音频） | `ffmpeg -c copy` 切不准关键帧、丢多音轨/字幕、10-bit HDR 转 8-bit 悄悄掉画质 | 默认帧准确重编码，保留全音轨与重排字幕，显式提示色彩/位深降级 |
| **`bin/dkit`** | 照片转扫描件 PDF、无损合并 PDF | 手机拍照发灰带阴影、红章转灰度变黑、`insert_pdf` 合并丢书签和页内目录链接 | 分通道去阴影保红章 + 自动裁边纠偏；合并时手工重建书签、页码标签与命名链接 |

---

## 快速上手

### 安装

要求 **Python 3.10+**。克隆后运行安装脚本，将 `bin/*` 软链到 `~/.local/bin`：

```bash
git clone https://github.com/wanchenxing/agent-toolbox.git
cd agent-toolbox
./install.sh
```

`sess` 读取 Claude Code、Antigravity 和 Codex 明文记录只需 Python 标准库。解压 Codex 的 `.jsonl.zst` 时优先使用 Python 3.14+ 的 `compression.zstd`，缺少该模块时可运行 `python3 -m pip install zstandard`。

```bash
# Python 依赖（按需安装）
pip install -r requirements.txt

# macOS 系统工具依赖（供 peek / vkit 使用）
brew install ffmpeg poppler pandoc
```

> **平台说明**：`sess`、`peek`、`vkit` 及 `dkit pdf-merge` / `dkit scan --no-crop` 可跨平台运行；`dkit scan` 的默认自动纸张边框检测调用 macOS 原生 Vision 框架（非 macOS 环境会自动退化为跳过裁边），HEIC 回退转换与旧版 `.doc`/`.rtf` 提取使用 macOS 自带的 `sips` / `textutil`。

---

## 常用示例

### 1. `sess` — 翻看本地 Agent 会话历史

```bash
# 列出最近 7 天 Claude Code、Antigravity 和 Codex 的会话（跳过无真人发言的定时任务）
sess list

# 正则全文搜最近 30 天正文（自动折叠分叉重复，并输出下钻命令）
sess grep "refresh_token" -i

# 几个词分开写：同一场会话里每个词都出现才算命中，词可以落在不同的消息里
sess grep 开题 中期 查重

# 搜跑过的命令和命令输出 / 把子代理对话也搜进来
sess grep "pytest" -r tool
sess grep "锁文件哈希" --sub

# 查看某场会话中命中处的前后 2 条上下文（支持前缀短 ID 或子代理 ID）
sess show bbbb2222 -g "refresh_token" -C 2 --tools

# 多词下钻时，每个 -g 独立匹配，显示命中任一正则的消息和上下文
sess show bbbb2222 -g 'refresh_token' -g '(?i)timeout'

# 只查 Codex，默认最近 30 天，查全部历史再加 -a
sess grep "schema" -s codex
sess grep "schema" -s codex -a
```

典型 `sess grep` 输出形态（自动折叠分叉重复 + 引导二次下钻）：

```text
== Claude  bbbb2222  Auth Refactor (Fork)  共 1 处
  12-10 18:01  [Claude] 已定位 refresh_token 竞态问题，建议加互斥锁。
  （看前后文：sess show bbbb2222 -g refresh_token）

下面 1 场是分叉会话，命中的内容都在上面已经列过的会话里：
  Claude  aaaa1111  Auth Refactor  （1 处和 bbbb2222 相同）

扫了全部 2 场，1 场有命中，另有 1 场分叉会话含同样的内容
```

`list`、`grep` 和 `show` 默认查三个平台。用 `-s claude`、`-s anti` 或 `-s codex` 限定来源。`list` 和 `grep` 按会话最近活动时间筛选，分别默认 7 天和 30 天。用 `-d 天数` 调整范围，`-a` 不限时间。`show` 按 ID 查找，不受时间限制。

**会话正文缓存与升级**

- `list`、`grep` 和 `show` 共享本地 SQLite 缓存。Claude Code 主会话与 Antigravity 按需加载，Codex 批量读取后按会话 ID 合并。Claude Code 子代理、工具调用和输出按需读取原件。原始记录请保留。
- 首次查询或升级 Codex 旧库时需要解析原件，历史记录较多时会慢一些。之后按原件修改时间、大小、各平台解析代码指纹和相关元数据判断是否复用。即使只追加一句话，也会整份重读该文件，以保留跨消息的去重逻辑。修改帮助文字不会触发全量重建。
- 默认位置为 `~/.cache/sess/{claude,anti,codex}.sqlite3`，含可读正文，新建文件权限为 `0600`。查询某一来源时同步清理该数据根目录下确认已删除的原件对应的记录。无后台进程。
- 用 `SESS_CLAUDE_ROOT`、`SESS_ANTI_ROOT`、`SESS_CODEX_ROOT` 指定数据目录，用 `SESS_CLAUDE_CACHE`、`SESS_ANTI_CACHE`、`SESS_CODEX_CACHE` 分别指定缓存文件。若 Codex 缓存变量指向旧 JSONL 文件，保留它并使用同路径追加 `.sqlite3` 的数据库。
- Antigravity 的标题、父会话、子代理身份和代理名按会话校验。列表库读不完整时，当次查询跳过该平台缓存并提示。缓存无法写入时仍用原件完成查询。缺少解压库会提示并跳过必须解压的 Codex 文件。
- `sess codex-build` 可强制重建当前 Codex 根目录的缓存。重建失败时保留原库，其他根目录不受影响。旧版缓存表在首次写入新缓存时删除。

### 2. `peek` — 看图、看视频、看文档、量响度

```bash
peek info clip.mp4 report.pdf cover.png          # 一次性看清尺寸/帧率/帧数/旋转/HDR/页数
peek sheet clip.mp4 -f 0:10 -t 0:30 -e 1f        # 逐帧拼出带时间码与帧号的总览图
peek frame clip.mp4 12.5 300f                    # 精确抽取指定时刻/帧号整帧
peek zoom screenshot.png 0.1 0.2 0.5 0.4 3       # 按比例裁切并放大 3 倍
peek text report.pdf -p 3-10 --head 40           # 按页抽文字并控行数
peek grep contract.pdf "违约责任" -C 2           # 带页码搜索，自动补搜被换行拆开的词
peek loud final.mp4                              # 逐条音轨测量 LUFS / dBTP / LRA
```

### 3. `vkit` — 确定性音视频剪辑与探测

```bash
vkit probe talk.mp4 --scenes --silence --json          # 镜头切点与静音段（零静音时自动测底噪）
vkit cut talk.mp4 --start 00:05 --duration 12 -o c.mp4 # 帧准确重编码，保留全部音轨与重排字幕
vkit cut talk.mp4 --start 00:05 --end 00:17 -o c.mp4 --copy  # 极速流拷贝模式
vkit audio talk.mp4 -o voice.wav --sr 16000 --mono     # 抽取 16k 单声道 WAV 供 ASR 使用
```

### 4. `dkit` — 照片扫描件化与 PDF 无损合并

```bash
dkit scan p1.jpg p2.jpg -o scanned.pdf --mode clean    # 自动裁边 + 纠偏 + 去阴影保红章蓝字
dkit scan raw_scan.pdf -o clean_scan.pdf               # 逐页清理已有扫描 PDF
dkit pdf-merge ch1.pdf ch2.pdf -o book.pdf             # 合并并保留书签、页码标签与页内跳转
```

---

## 核心工程细节（Design Notes）

这四个脚本里最花心思的不是命令行参数，而是真实文件在边界条件下暴露出来的坑：

* **`sess`（语义降噪与多代理拓扑）**
  * **剥离非真人噪声**：Claude Code 中按块剔除 `<system-reminder>`、`task-notification`、`isCompactSummary` 及非真人 `origin`，保留斜杠命令参数；对用户中途插话的 `queued_command` 与紧随其后的普通消息做自动去重。
  * **分叉会话去重**：按 `(timestamp, role, offset, snippet)` 在跨会话间识别分叉共享历史，避免一次 `grep` 被分叉副本刷屏，同时把分叉关系清晰折叠在末尾。
  * **三家子代理还原**：Claude 通过工具调用配对 `agentId` 并优先保留带 `.meta.json` 的子代理原件；Antigravity 只读打开 `conversation_summaries.db` 并将 `<SYSTEM_MESSAGE>` / `send_message` 拆分为 `任务书 / 追加指令 / 汇报 / 代理间通信`；Codex 流式解压 `.jsonl.zst`，合并同 ID 分页记录、跳过内部安全审批子代理，并按 `subagent_history_start_ordinal` 切掉子代理继承的主会话历史。
* **`peek`（高准确度媒体与文档解析）**
  * **PTS 校验抽帧**：拒绝用“时间 × 平均帧率”猜帧号，先从 `ffprobe` 建立真实帧时间轴，再通过 `showinfo` 核对解出帧的 PTS，解决 VFR、非关键帧起播和 B 帧容器错位。
  * **中文 PDF 与表格实战坑**：内置康熙部首码点映射表（修复 macOS“打印为 PDF”导致常用字变成部首搜不到的问题）；直接解析 `.xlsx` 底层 OOXML 标记未缓存计算结果的公式格；用 `pdfimages` 在百毫秒级识别含大图的页面并自动剔除模板底图/水印；`grep` 额外执行去空白/跨行回退匹配，补回被换行拆断的关键词。
* **`vkit`（安全写入与色彩/字幕保真）**
  * **原子写与信号回收**：所有输出先写临时文件、校验时长和帧数后再 `os.replace`；拦截 `SIGTERM`/`SIGHUP` 确保中断时同步终止子进程 `ffmpeg` 并清理半成品。
  * **色彩与字幕处理**：10-bit 源自动走 `libx265` 保留 10-bit 及色彩元数据，8-bit 强制 `yuv420p` 保播放兼容性，并在发生色度采样/位深/透明通道降级时给出明确提醒；手动导出并重排 SRT/ASS 字幕时间轴，规避 `ffmpeg` 剪辑跨起点字幕时的时长错乱。
* **`dkit`（文档视觉清理与 PDF 坐标重建）**
  * **纸张裁边与去阴影**：按源码 SHA1 缓存自编译的 macOS Vision 检测小工具，沿初检边框做双向亮度台阶采样 + 迭代 SVD 直线拟合剥离信封/桌面边缘；对越界纸角采用“先垫黑、去阴影后再刷白”策略防止边缘发黄；三通道独立光照估计实现去阴影同时保留红章蓝字。
  * **PyMuPDF 合并补全**：针对 `insert_pdf` 丢失书签、页码标签和命名页内链接的限制，按 `cropbox` 偏移与 `rotation_matrix` 手工反算坐标，无损还原目录跳转。

---

## 接入 Agent 工作流

把工具写出来只完成了一半，另一半是让 Agent **知道什么时候该用它**。仓库中的 [`rules/local-scripts.md`](rules/local-scripts.md) 给出了一个可直接放入 Claude Code（`CLAUDE.md`）或 Antigravity 全局规则目录的指令模板。

---

## 测试

仓库包含基于合成夹具的单元测试（不依赖任何真实聊天记录或外部素材）：

```bash
python3 -m unittest discover -s tests -v
```

---

## License

[MIT](LICENSE)
