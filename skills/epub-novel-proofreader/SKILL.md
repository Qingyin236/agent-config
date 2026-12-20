---
name: epub-novel-proofreader
description: 批量校对本地 EPUB 中文小说中的错别字、明显语病、乱码与盗版站广告，保持原书排版与文风，并输出校对日志与全新 EPUB 文件。当用户要求校对、纠错、去广告或清洗本地 .epub 小说时触发。
---

# EPUB 小说批量校对技能

用于安全、低成本地清洗和校对本地 `.epub` 小说资源，解决错别字、OCR 误识、标点残缺、明显语病与盗版站点广告问题，同时严格保留原书排版、目录、封面与作者文风。

## 目录安装位置

将本目录放到对应工具的 Skills 目录中即可生效：

- **OpenCode**：`~/.config/opencode/skills/epub-novel-proofreader/`（全局）或 `.opencode/skills/epub-novel-proofreader/`（项目级）
- **Antigravity (AGY)**：`~/.gemini/antigravity/skills/epub-novel-proofreader/`（全局）或 `.agent/skills/epub-novel-proofreader/`（项目级）

目录结构：

```text
epub-novel-proofreader/
├── SKILL.md
└── scripts/
    └── epub_proofread.py
```

## 运行前检查

1. **安装唯一第三方依赖**（用于安全解析 XHTML，不破坏标签）：
   ```bash
   pip install beautifulsoup4
   ```
2. **配置任意 OpenAI 兼容模型接口**（推荐性价比高、中文能力强的模型，如 DeepSeek / Qwen / Gemini 或本地 Ollama）：
   ```bash
   export OPENAI_API_KEY="你的API_KEY"
   export OPENAI_BASE_URL="https://api.deepseek.com/v1"   # 示例，本地 Ollama 可填 http://localhost:11434/v1
   export OPENAI_MODEL="deepseek-chat"
   ```

## 标准执行流程（Agent 必读）

收到用户的 EPUB 校对请求时，严格按以下步骤执行，**禁止直接将整本小说正文读入对话上下文逐章手改**：

### 第 1 步：确认输入与备份原则
- 确认目标 `.epub` 文件的绝对路径。
- 绝不覆写原文件；默认输出到同目录下的 `<原文件名>_proofread.epub`，并生成 `<原文件名>_proofread.log.jsonl` 校对日志。

### 第 2 步：先试跑 2–3 章（推荐）
先使用 `--max-chapters 3 --dry-run` 试跑前几章，抽查校对日志，确认模型没有过度润色或误改专有名词（人名、功法名、地名等）：

```bash
python3 scripts/epub_proofread.py "/path/to/book.epub" \
  --max-chapters 3 \
  --dry-run
```

如果用户提供了专属词表（如容易被误改的主角名、特殊设定词），通过 `--glossary "萧炎,魂殿,斗气"` 传入。

### 第 3 步：全书并发校对（支持断点续传）
确认试跑效果满意后，执行全书校对：

```bash
python3 scripts/epub_proofread.py "/path/to/book.epub" \
  --workers 4 \
  --resume
```

- 如果中途因限流或断网中断，直接重新运行同一条命令（带上 `--resume`）即可从上次完成的章节继续。
- 如果只需要去除乱码和常见网站广告、不调用 LLM，可加 `--clean-only`。

### 第 4 步：结果交付与抽检
完成后向用户汇报：
1. 输出的新 EPUB 路径与校对日志路径。
2. 共处理章节数、规则清理条数、AI 纠错条数、跳过或失败章节数。
3. 从 `.log.jsonl` 中抽取 5–10 条典型修改样例（原文 → 修改后 + 原因）供用户快速复核。

## 校对红线（不可违背）

- **只做 Diff 替换，不做全文重写**：脚本强制模型只输出 `orig -> fixed` 片段，并校验原文精确匹配与长度比例，防止模型吞段、漏字或篡改剧情。
- **保留网文风格**：不润色文笔，不改写人物口癖、方言、网络热词与刻意为之的谐音梗。
- **保持 EPUB 合规**：输出时严格将 `mimetype` 作为首个无压缩条目写入，封面、CSS、字体、目录（NCX/NAV）与图片原样保留。
