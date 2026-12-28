---
name: epub-novel-proofreader
description: 使用当前会话模型（免 API Key）校对本地 EPUB 中文小说中的错别字、OCR 误识、明显语病与盗版站广告，严格保留原书排版、目录、内联标签与文风。流程为 extract 解包 → 逐批生成 edits/*.edits.json → apply --dry-run 预检 → apply 原子打包。当用户要求校对、纠错、去广告或清洗本地 .epub 小说时触发。
---

# EPUB 小说校对技能（免 API Key 原生 Agent 模式）

复用当前 OpenCode / Antigravity 会话模型完成 `.epub` 小说的清洗与 Diff 校对，无需外部 API Key；Python 脚本负责严格解析、快照校验、疑点与广告候选管理及原子重打包。

## 依赖

```bash
python3 -m pip install beautifulsoup4
```

使用 Python 3.10+。Windows 可将 `python3` 替换为 `py -3`，PowerShell 每条命令写在
一行，工作目录使用 `Join-Path $env:TEMP 'epub_work_book1'` 等独立路径。脚本路径相对
本技能目录解析；使用绝对路径调用脚本，保留用户工程的当前工作目录。

## 工作模式与默认行为

`extract` 与 `apply` 支持三种模式（通过 `--mode` 指定，`apply` 默认沿用 `manifest.json` 中的模式）：

| 模式 | 行为 | 广告处理 | 未提交 `edits.json` |
|---|---|---|---|
| `both`（默认） | 纠错 + 广告候选扫描 | **仅生成待确认候选，绝不自动删除** | 报错（除非 `--allow-partial`） |
| `proofread` | 只纠错 | 完全关闭广告扫描与广告删除 | 报错（除非 `--allow-partial`） |
| `ads-only` | 只去广告 | 仅生成待确认候选，批准后删除 | 正常跳过并保留原章节 |

- **旧参数兼容**：`extract --no-clean-ads` 已弃用，自动映射为 `--mode proofread`（并向 stderr 输出提示）；与 `--mode ads-only` 同用会报错退出。
- **乱码与隐形字符策略**：
  - 仅自动清理确认无语义的零宽空格（`U+200B`）与正文残余 BOM（`U+FEFF`）。
  - **保留替换字符（`U+FFFD`）** 并记为缺字疑点（`suspect`），供人工/模型核对。
  - **保留有语义的零宽连接符与方向控制字符**（`ZWNJ`/`ZWJ`/`LRM`/`RLM`/`LRE`–`RLO`/`LRI`–`PDI`/`ALM`）。
  - 章节字节解码严格失败（绝不使用 `errors="replace"`），报错并指出章节与编码原因。

## 标准工作流程

**禁止将整本 EPUB 正文一次性读入上下文或整章重写**；**每本书必须使用独立工作目录**（脚本记录源 EPUB 与各章 SHA-256，防止混用不同版本或不同书籍的编辑文件）。

### 第 1 步：解包正文（`extract`）

严格按 OPF spine 阅读顺序解析 XHTML/HTML（支持 `my%20chapter.xhtml` 等 URL 转义路径；优先按 EPUB3 `properties="nav"` 与 EPUB2 `guide type="toc"` 跳过目录页；OPF 损坏或引用丢失直接报错退出）。

```bash
python3 scripts/epub_proofread.py extract "/path/to/book.epub" \
  -w "/tmp/epub_work_book1" \
  --mode both \
  --exclude "cover,titlepage,notes" \
  --chunk-chars 6000
```

常用参数：
- `--mode {both,proofread,ads-only}`：默认 `both`。
- `--exclude`：按文件名/路径关键词跳过封面、扉页、说明页等（目录页已优先按元数据跳过）。
- `--max-chapters N`：仅解包前 `N` 章试跑；`manifest.json` 与后续 `apply` 结果会明确标注为 **部分处理**。试跑确认后，可在同一工作目录重新运行 `extract`（不加 `--max-chapters`，保持 `--exclude` 与 `--chunk-chars` 不变），已有的 `edits/*.edits.json` 会完整保留并复用。
- `--chunk-chars N`：长章按段落边界切分的字符预算（默认 `6000`，`0` 不切分），切片附带 `[只读参考]` 相邻段落上下文（仅供理解，勿编辑）。

输出结构：
- `manifest.json`（v2）：源书 SHA-256、章节哈希、模式、广告候选 `ad_candidates`、缺字疑点 `suspects` 及分片映射 `chunks`。
- `extract.log.jsonl`：规则预清预览、广告候选、缺字疑点与摘要。
- `chapters/`：单片章节为 `001_<stem>.txt`；长章切片为 `001_<stem>.part01.txt`、`part02.txt` 等。
  - 普通单节点段落以 `[N<id>] "..."` 表示（JSON 字符串格式，`\n`、`\t` 与隐形语义字符均可见并精确对应原文节点）。
  - 含内联标签（如 `<em>`、`<span>`、`<ruby>`）的段落额外提供 `CONTEXT: "..."` 完整段落上下文，方便识别跨标签错误。
- `edits/`：存放各章（或各分片）的 `*.edits.json`。

### 第 2 步：分批校对并写入 `edits/*.edits.json`

1. **先试跑前 2–3 章**：每次读取 1–2 个章节（或长章分片）文本，输出同名 `edits/<base>.edits.json`（分片为 `edits/<base>.part01.edits.json`）。
2. **JSON 格式**：
   ```json
   {
     "edits": [
       {
         "id": 12,
         "orig": "他以经来到了门口",
         "fixed": "他已经来到了门口",
         "reason": "错别字"
       }
     ],
     "suspects": [
       {
         "paragraph_id": 15,
         "id": 18,
         "text": "以<em>经</em>",
         "reason": "疑似错字跨内联标签，保留原文待人工确认"
       }
     ]
   }
   ```
   - **无修改章节必须显式写入 `{"edits": []}`**，表示已检查且无修改。
   - **批准删除广告候选**（仅在获得用户明确批准后）：在对应章节的 `edits` 中加入 `approved: true` 且 `fixed: ""` 的条目，并带上候选的 `candidate_id`（或精确匹配已记录的 `id` 与 `orig`）：
     ```json
     {
       "id": 3,
       "orig": "笔趣阁最新章节无弹窗阅读 www.example.com",
       "fixed": "",
       "candidate_id": "001_ch01:ad1",
       "approved": true,
       "reason": "用户确认删除站点推广句"
     }
     ```
     未批准的广告候选一律保留原文，仅记录到日志。跨内联标签的广告候选不可整段直接删除，需人工核对后按节点处理。
   - 试跑完成后先向用户展示修改样例、广告候选和疑点，确认无误再继续处理其余章节。

### 第 3 步：预检（`apply --dry-run`）

`--dry-run` 与正式 `apply` 共用同一套校验与 XHTML 回验流水线：

```bash
python3 scripts/epub_proofread.py apply "/tmp/epub_work_book1" --dry-run
```

- 默认写入 `<原文件名>_proofread.dryrun.jsonl`（传 `-o` 时按输出文件名生成 `.dryrun.jsonl`），不生成 EPUB。
- 若需在尚未完成全书时先验证已提交章节，可加 `--allow-partial`（只跳过未提交 `edits.json` 的章节并保持其原始内容；无效 JSON、定位失败、重复、重叠或源变更仍严格报错）。

### 第 4 步：正式原子打包（`apply`）

```bash
python3 scripts/epub_proofread.py apply "/tmp/epub_work_book1" \
  -o "/path/to/book_proofread.epub"
```

- 省略 `-o` 时输出 `<原文件名>_proofread.epub` 与 `<原文件名>_proofread.log.jsonl`；**禁止覆写原书**。
- 先写同目录临时文件并回验 ZIP CRC、`mimetype`（首条目且 `ZIP_STORED`）、条目集合及未修改条目字节一致，全部通过后原子替换发布；校验或打包失败绝不留半成品。
- **退出码**：
  - `0`：全部校验通过（`ads-only` 模式下未提交 JSON 的章节保持原样并正常退出）。
  - `1`：致命错误（源文件不存在/哈希变化、旧版清单不兼容、OPF/解码失败、试图覆写原书、打包校验失败）。
  - `2`：校验未通过（缺章、JSON 无效、定位失败、重复/重叠/连锁冲突、越界修改、长度/相似度拦截、XHTML 回验失败）。
- **日志统计**：JSONL 末尾 `{"type": "summary", ...}` 与终端输出均统计：已检查、无修改、待处理、规则修改、模型修改、批准删广告、广告候选保留、疑点、拦截/错误。

## 校验与校对红线

- **快照预定位与冲突拦截**：所有编辑均在单份原始节点快照上预定位。
  - `orig` 在节点内出现 `0` 次（含依赖前一条修改结果的连锁编辑）→ 拦截。
  - `orig` 在节点内出现 `≥2` 次（如 `以经` 出现两次）→ 拦截，须补充更长、唯一匹配的上下文。
  - 同节点任意两条修改区间重叠 → 双方全部拦截。
  - 分片 `partXX.edits.json` 引用只读上下文节点 → 拦截。
- **合理的改写幅度限制**：
  - 普通纠错允许短片段单字/双字补漏或删重（`len(orig) <= 6` 且 `|Δlen| <= 2`）。
  - 长片段须满足 `0.50 <= len(fixed)/len(orig) <= 1.80`、防大跨度增删及 `len(orig) >= 12` 时相似度 `>= 0.60`。
  - 未获 `approved: true` 的整段清空一律拦截。
- **内联标签与文风保护**：
  - 保留 `<em>`、`<span>`、`<ruby>`/`<rt>`/`<rp>` 等结构及属性/链接，修改后自动对比结构签名并在源为良构 XML 时重新做 XML 良构校验；跨内联标签问题记入 `suspects`。
  - 保护人名、旧译名、地名、设定词、方言、口癖、民国译本/古典白话时代用语（如“甚是、未几、颇觉、这厮”）。
  - 多段连续对话仅在段首加前引号、末段才闭合属中文正常排版规范，**严禁强行补闭合引号**。
  - 证据不足时一律记录疑点，不臆改。
- **旧版清单迁移**：遇到缺少 `source_sha256` 或 `manifest_version < 2` 的旧清单时，工具会拒绝回写并保留原有 `edits/` 目录，请新建独立工作目录重新 `extract` 后逐章迁移核对。
