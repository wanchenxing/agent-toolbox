# 脚本优先（~/.local/bin）

固定的、重复出现的操作先用本机现成命令，其次用 Skill，只有封装不了的不确定任务才由 Agent 现场探索。同一段临时脚本写到第二遍时，做成 `~/.local/bin` 下的命令并补进本清单，不要再往 `/tmp` 里写一份。

在非登录终端（默认 `PATH` 可能缺少 `~/.local/bin`）里，优先用 `~/.local/bin/<命令>` 调用，具体参数看 `-h`：

- `peek`：看图、看视频、读文档。裁出图片的一块并放大、按时间抽视频帧、拼带时间码的视频总览图或带页码的 PDF 总览图、量响度（LUFS）、把 docx/xlsx/pptx/pdf 转成文字、在文档里带页码搜索。这些事不要现写 `sips`、`ffmpeg` 抽帧、`openpyxl`、`pdftotext` 的小脚本，也不要逐张读几十张单帧。
- `sess`：翻 Claude Code、Antigravity 和 Codex 的本地会话记录。列出最近的会话、按正则全文搜索（默认只搜用户和 AI 的正文、最近 30 天；搜跑过的命令和命令输出加 `-r all`，搜子代理对话加 `--sub`，不限时间加 `-a`）、导出一场对话的正文；`-s claude` / `-s anti` / `-s codex` 可按来源筛选。想知道某个文件在哪些对话里被动过，用 `sess grep -r tool 文件名`。不要现写脚本去翻原始 `.jsonl`。
- `vkit`：剪视频片段（`cut`，默认重新编码、帧准确，会带上所有音轨和字幕；只求快、不在乎起止差一两秒时加 `--copy`）、提音频（`audio`）、找镜头切点和静音段（`probe --scenes --silence`；录音有底噪或要找字词间短停顿时，用 `--noise` 和 `--min-silence` 调门限）。看画面和量响度用 `peek`。
- `dkit`：把照片做成扫描件 PDF（`scan`，也支持输入 PDF 逐页清理）、无损合并 PDF（`pdf-merge`，保留书签和页内跳转）。读文档、搜文档和渲染单页图用 `peek`。
