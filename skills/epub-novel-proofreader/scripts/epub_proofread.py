#!/usr/bin/env python3
"""
EPUB 中文小说批量清洗与 AI 校对脚本（Diff 模式）
适用于 OpenCode / Antigravity (AGY) Skill 或独立命令行运行。

特点：
1. 原样保留 EPUB 封面、图片、CSS、字体与目录结构，严格按规范无压缩写入 mimetype。
2. 先执行零成本规则清洗（乱码字符、零宽字符、常见盗版站广告）。
3. 调用任意 OpenAI 兼容 API（DeepSeek / Qwen / Gemini / OpenAI / 本地 Ollama）执行 Diff 校对：
   仅返回“原片段 -> 修正片段”的 JSON 列表，不重写整章，省 Token 且不改文风、不吞段。
4. 内置并发处理、JSONL 校对日志、断点续传（--resume）与试跑预览（--dry-run）。

依赖：
    pip install beautifulsoup4
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    from bs4 import BeautifulSoup, NavigableString
except ImportError:
    print(
        "缺少依赖 beautifulsoup4，请先安装：pip install beautifulsoup4",
        file=sys.stderr,
    )
    sys.exit(1)


# 常见无害规则清洗：零宽字符、替换乱码符等
INVISIBLE_CHARS_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff\ufffd]")

# 常见盗版站内嵌广告句正则（可按需增减）
DEFAULT_AD_PATTERNS = [
    re.compile(r"^\s*.*?(?:笔趣阁|顶点小说|飘天文学|奇书网|八一中文网|新笔趣阁|uu看书|69书吧).*?(?:最新章节|无弹窗|首发|阅读|手机版|网址|www\.|\.com|\.net|\.cc|\.org).*$", re.IGNORECASE),
    re.compile(r"^\s*【?(?:请记住本站域名|本站网址|永久域名|手机阅读请访问|一秒记住|记住本站|天才一秒记住).*$", re.IGNORECASE),
    re.compile(r"^\s*.*?(?:投推荐票|求月票|求推荐票|求收藏|加入书签|上一章|下一章|返回目录)\s*$"),
]

SYSTEM_PROMPT = """你是一名严谨的中文小说文字校对员。
你的唯一任务是找出文本中明确的：
1. 错别字（同音字、形近字、OCR 识别错误，如“的/地/得”明显错用、“已/己”、“再/在”、“像/象”等）
2. 明显漏字、多字或重复打字
3. 明显标点错误（如缺失半边引号、明显错用的句号/逗号）
4. 明显语病或不通顺的残句

严格禁止：
- 禁止润色文风、改写句子结构、扩写或精简内容
- 禁止改动人物姓名、地名、功法/技能名、专有名词、方言、口癖与网文常见梗
- 没有明显错误时，不要硬找问题，直接返回 {"edits": []}

输出格式要求：
必须严格返回合法的 JSON 对象，不要包含 Markdown 代码块或任何多余解释，格式如下：
{
  "edits": [
    {
      "id": 0,
      "orig": "原文中包含错误的短片段（保持足够上下文以便唯一定位）",
      "fixed": "修正后的对应片段",
      "reason": "错别字/漏字/标点/语病"
    }
  ]
}
"""


@dataclass
class EditRecord:
    chapter: str
    paragraph_id: int
    orig: str
    fixed: str
    reason: str
    source: str  # "rule" or "llm"


def parse_spine_xhtml_paths(zf: zipfile.ZipFile) -> List[str]:
    """按 OPF spine 顺序解析 EPUB 中的 XHTML/HTML 正文路径。"""
    names = set(zf.namelist())
    if "META-INF/container.xml" in names:
        try:
            container = ET.fromstring(zf.read("META-INF/container.xml"))
            rootfile = container.find(".//{*}rootfile")
            if rootfile is not None and rootfile.attrib.get("full-path"):
                opf_path = rootfile.attrib["full-path"]
                opf_dir = os.path.dirname(opf_path)
                opf_root = ET.fromstring(zf.read(opf_path))

                manifest: Dict[str, Tuple[str, str]] = {}
                for item in opf_root.findall(".//{*}manifest/{*}item"):
                    item_id = item.attrib.get("id", "")
                    href = item.attrib.get("href", "")
                    media_type = item.attrib.get("media-type", "")
                    full_href = os.path.normpath(os.path.join(opf_dir, href)).replace("\\", "/")
                    manifest[item_id] = (full_href, media_type)

                spine_files: List[str] = []
                for itemref in opf_root.findall(".//{*}spine/{*}itemref"):
                    idref = itemref.attrib.get("idref", "")
                    if idref in manifest:
                        href, mtype = manifest[idref]
                        if (
                            href in names
                            and ("html" in mtype or href.lower().endswith((".xhtml", ".html", ".htm")))
                        ):
                            spine_files.append(href)
                if spine_files:
                    return spine_files
        except Exception:
            pass

    # 回退方案：按文件名排序筛选所有 html/xhtml
    return sorted(
        n for n in names
        if n.lower().endswith((".xhtml", ".html", ".htm"))
        and not os.path.basename(n).lower().startswith(("nav.", "toc."))
    )


def clean_text_by_rules(text: str, clean_ads: bool) -> Tuple[str, Optional[str]]:
    """对单段纯文本进行规则清理，返回 (清理后文本, 原因或None)。"""
    cleaned = INVISIBLE_CHARS_RE.sub("", text)
    if clean_ads:
        for pattern in DEFAULT_AD_PATTERNS:
            if pattern.match(cleaned.strip()):
                return "", "规则清除广告句"
    if cleaned != text:
        return cleaned, "规则清除乱码/隐形字符"
    return text, None


def call_openai_compatible_api(
    base_url: str,
    api_key: str,
    model: str,
    user_prompt: str,
    timeout: int = 90,
    max_retries: int = 3,
) -> Dict:
    """使用标准库 urllib 调用任意 OpenAI 兼容的 chat/completions 接口。"""
    url = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }

    last_err: Optional[Exception] = None
    for attempt in range(1, max_retries + 1):
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                content = body["choices"][0]["message"]["content"].strip()
                # 兼容部分模型仍可能包裹 ```json ... ``` 的情况
                if content.startswith("```"):
                    content = re.sub(r"^```(?:json)?\s*", "", content)
                    content = re.sub(r"\s*```$", "", content)
                return json.loads(content)
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")
            # 部分本地模型不支持 response_format，自动降级重试一次
            if e.code == 400 and "response_format" in payload:
                payload.pop("response_format", None)
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                continue
            last_err = RuntimeError(f"HTTP {e.code}: {err_body[:300]}")
        except Exception as e:
            last_err = e

        if attempt < max_retries:
            time.sleep(2 * attempt)

    raise RuntimeError(f"API 调用失败（已重试 {max_retries} 次）: {last_err}")


def chunk_paragraphs(
    paragraphs: List[Tuple[int, str]], max_chars: int
) -> List[List[Tuple[int, str]]]:
    """按字符数切分段落批次，避免单次请求过长。"""
    chunks: List[List[Tuple[int, str]]] = []
    current: List[Tuple[int, str]] = []
    cur_len = 0
    for pid, text in paragraphs:
        tlen = len(text)
        if current and cur_len + tlen > max_chars:
            chunks.append(current)
            current = []
            cur_len = 0
        current.append((pid, text))
        cur_len += tlen
    if current:
        chunks.append(current)
    return chunks


def extract_editable_nodes(soup: BeautifulSoup) -> List[NavigableString]:
    """
    提取正文可校对的文本节点（仅限 <p>、<h1>-<h4> 内的文本节点），
    避免修改 <title>、<script>、<style> 或破坏内联标签结构。
    """
    body = soup.find("body")
    if body is None:
        return []
    nodes: List[NavigableString] = []
    for tag in body.find_all(["p", "h1", "h2", "h3", "h4"]):
        for child in tag.descendants:
            if isinstance(child, NavigableString) and child.parent.name not in ("script", "style", "rt", "rp"):
                if str(child).strip():
                    nodes.append(child)
    return nodes


def is_safe_edit(orig: str, fixed: str, para_text: str) -> bool:
    """校验模型返回的局部替换是否安全，防止幻觉删段或过度扩写。"""
    if not orig or orig == fixed:
        return False
    if orig not in para_text:
        return False
    ratio = len(fixed) / max(len(orig), 1)
    if ratio < 0.5 or ratio > 1.8:
        return False
    return True


def process_chapter(
    chapter_path: str,
    raw_bytes: bytes,
    args: argparse.Namespace,
    glossary: List[str],
) -> Tuple[str, bytes, List[EditRecord], Optional[str]]:
    """处理单个 XHTML 章节，返回 (路径, 新字节, 修改记录列表, 错误信息或None)。"""
    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raw_text = raw_bytes.decode("gb18030", errors="replace")

    # 保留原始 XML 声明（如有）
    xml_decl_match = re.match(r"^\s*(<\?xml[^>]*\?>\s*)", raw_text)
    xml_decl = xml_decl_match.group(1) if xml_decl_match else ""

    soup = BeautifulSoup(raw_text, "html.parser")
    nodes = extract_editable_nodes(soup)
    records: List[EditRecord] = []

    # 1. 规则清洗
    llm_candidates: List[Tuple[int, str]] = []
    for idx, node in enumerate(nodes):
        original_str = str(node)
        cleaned_str, rule_reason = clean_text_by_rules(original_str, clean_ads=not args.no_clean_ads)
        if rule_reason:
            records.append(
                EditRecord(
                    chapter=chapter_path,
                    paragraph_id=idx,
                    orig=original_str.strip(),
                    fixed=cleaned_str.strip(),
                    reason=rule_reason,
                    source="rule",
                )
            )
            new_ns = NavigableString(cleaned_str)
            node.replace_with(new_ns)
            nodes[idx] = new_ns
            original_str = cleaned_str

        if original_str.strip() and len(original_str.strip()) >= 2:
            llm_candidates.append((idx, original_str))

    # 2. LLM Diff 精校
    if not args.clean_only and llm_candidates:
        batches = chunk_paragraphs(llm_candidates, args.chunk_chars)
        glossary_hint = (
            f"专有名词白名单（请勿修改）：{'、'.join(glossary)}\n\n"
            if glossary
            else ""
        )

        for batch in batches:
            lines = [f"[{pid}] {txt}" for pid, txt in batch]
            user_prompt = (
                f"{glossary_hint}请校对以下小说段落，仅返回存在明确错误的局部替换 JSON：\n\n"
                + "\n".join(lines)
            )
            try:
                result = call_openai_compatible_api(
                    base_url=args.base_url,
                    api_key=args.api_key,
                    model=args.model,
                    user_prompt=user_prompt,
                    timeout=args.timeout,
                )
            except Exception as e:
                return chapter_path, raw_bytes, records, str(e)

            edits = result.get("edits", [])
            if not isinstance(edits, list):
                continue

            for edit in edits:
                if not isinstance(edit, dict):
                    continue
                pid = edit.get("id")
                orig = str(edit.get("orig", ""))
                fixed = str(edit.get("fixed", ""))
                reason = str(edit.get("reason", "校对"))
                if not isinstance(pid, int) or pid < 0 or pid >= len(nodes):
                    continue

                cur_node = nodes[pid]
                cur_text = str(cur_node)
                if is_safe_edit(orig, fixed, cur_text):
                    new_text = cur_text.replace(orig, fixed, 1)
                    if cur_node.parent is not None:
                        new_ns = NavigableString(new_text)
                        cur_node.replace_with(new_ns)
                        nodes[pid] = new_ns
                        records.append(
                            EditRecord(
                                chapter=chapter_path,
                                paragraph_id=pid,
                                orig=orig,
                                fixed=fixed,
                                reason=reason,
                                source="llm",
                            )
                        )

    output_html = str(soup)
    if xml_decl and not output_html.lstrip().startswith("<?xml"):
        output_html = xml_decl + output_html

    return chapter_path, output_html.encode("utf-8"), records, None


def load_checkpoint(log_path: Path) -> Tuple[set, Dict[str, List[dict]]]:
    """读取已有的 JSONL 日志以支持断点续传。"""
    done_chapters = set()
    chapter_edits: Dict[str, List[dict]] = {}
    if not log_path.exists():
        return done_chapters, chapter_edits
    with log_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if obj.get("type") == "chapter_done":
                    done_chapters.add(obj["chapter"])
                elif obj.get("type") == "edit":
                    chapter_edits.setdefault(obj["chapter"], []).append(obj)
            except json.JSONDecodeError:
                continue
    return done_chapters, chapter_edits


def write_epub(
    src_epub: Path,
    dst_epub: Path,
    modified_files: Dict[str, bytes],
) -> None:
    """按 EPUB 规范重新打包（mimetype 必须首个且无压缩）。"""
    with zipfile.ZipFile(src_epub, "r") as zin, zipfile.ZipFile(
        dst_epub, "w", compression=zipfile.ZIP_DEFLATED
    ) as zout:
        # 1. 优先写入无压缩的 mimetype
        if "mimetype" in zin.namelist():
            zout.writestr("mimetype", zin.read("mimetype"), compress_type=zipfile.ZIP_STORED)
        else:
            zout.writestr("mimetype", b"application/epub+zip", compress_type=zipfile.ZIP_STORED)

        # 2. 写入其余全部文件
        for item in zin.infolist():
            if item.filename == "mimetype":
                continue
            if item.filename in modified_files:
                zout.writestr(item.filename, modified_files[item.filename], compress_type=zipfile.ZIP_DEFLATED)
            else:
                zout.writestr(item, zin.read(item.filename))


def main() -> None:
    parser = argparse.ArgumentParser(description="EPUB 中文小说批量清洗与 AI 校对工具（Diff 模式）")
    parser.add_argument("input_epub", type=Path, help="输入的本地 EPUB 文件路径")
    parser.add_argument("-o", "--output", type=Path, default=None, help="输出 EPUB 路径（默认：<原文件名>_proofread.epub）")
    parser.add_argument("--api-key", default=os.environ.get("OPENAI_API_KEY", ""), help="OpenAI 兼容 API Key")
    parser.add_argument("--base-url", default=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"), help="OpenAI 兼容 Base URL")
    parser.add_argument("--model", default=os.environ.get("OPENAI_MODEL", "deepseek-chat"), help="模型名称")
    parser.add_argument("--workers", type=int, default=4, help="并发线程数（默认 4）")
    parser.add_argument("--chunk-chars", type=int, default=1800, help="单次请求最大字符数（默认 1800）")
    parser.add_argument("--timeout", type=int, default=90, help="单次 API 超时秒数（默认 90）")
    parser.add_argument("--glossary", default="", help="逗号分隔的专有名词白名单，例如：萧炎,魂殿,斗气")
    parser.add_argument("--max-chapters", type=int, default=0, help="仅处理前 N 章（用于试跑，0 表示全部）")
    parser.add_argument("--clean-only", action="store_true", help="仅执行本地规则清理，不调用 LLM")
    parser.add_argument("--no-clean-ads", action="store_true", help="关闭内置盗版站广告句正则清理")
    parser.add_argument("--resume", action="store_true", help="启用断点续传，跳过日志中已完成的章节")
    parser.add_argument("--dry-run", action="store_true", help="只输出校对日志，不生成新的 EPUB 文件")
    args = parser.parse_args()

    if not args.input_epub.exists():
        print(f"找不到输入文件：{args.input_epub}", file=sys.stderr)
        sys.exit(1)

    if not args.clean_only and not args.api_key:
        print(
            "未设置 API Key。请配置环境变量 OPENAI_API_KEY 或传入 --api-key，"
            "如果只想做本地规则清洗请加上 --clean-only。",
            file=sys.stderr,
        )
        sys.exit(1)

    output_epub = args.output or args.input_epub.with_name(f"{args.input_epub.stem}_proofread.epub")
    log_path = output_epub.with_suffix(".log.jsonl")
    glossary = [w.strip() for w in args.glossary.split(",") if w.strip()]

    with zipfile.ZipFile(args.input_epub, "r") as zf:
        spine_chapters = parse_spine_xhtml_paths(zf)
        if args.max_chapters > 0:
            spine_chapters = spine_chapters[: args.max_chapters]
        chapter_bytes_map = {ch: zf.read(ch) for ch in spine_chapters}

    done_chapters = set()
    if args.resume:
        done_chapters, _ = load_checkpoint(log_path)
        if done_chapters:
            print(f"[续传] 已跳过 {len(done_chapters)} 个已完成章节")

    pending_chapters = [ch for ch in spine_chapters if ch not in done_chapters]
    print(f"共定位 {len(spine_chapters)} 个正文文件，本次待处理 {len(pending_chapters)} 个...")

    # 如果启用续传且已有部分输出，可优先读取已输出 EPUB 中的修改结果
    modified_files: Dict[str, bytes] = {}
    if args.resume and output_epub.exists():
        with zipfile.ZipFile(output_epub, "r") as zprev:
            for ch in done_chapters:
                if ch in zprev.namelist():
                    modified_files[ch] = zprev.read(ch)

    total_rule_edits = 0
    total_llm_edits = 0
    failed_chapters: List[Tuple[str, str]] = []

    log_mode = "a" if args.resume else "w"
    with log_path.open(log_mode, encoding="utf-8") as log_f:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            future_map = {
                pool.submit(process_chapter, ch, chapter_bytes_map[ch], args, glossary): ch
                for ch in pending_chapters
            }
            completed = 0
            for fut in concurrent.futures.as_completed(future_map):
                ch, new_bytes, records, err = fut.result()
                completed += 1
                if err:
                    failed_chapters.append((ch, err))
                    print(f"[{completed}/{len(pending_chapters)}] 失败 {ch}: {err}", file=sys.stderr)
                    continue

                modified_files[ch] = new_bytes
                rule_cnt = sum(1 for r in records if r.source == "rule")
                llm_cnt = sum(1 for r in records if r.source == "llm")
                total_rule_edits += rule_cnt
                total_llm_edits += llm_cnt

                for rec in records:
                    log_f.write(json.dumps({"type": "edit", **asdict(rec)}, ensure_ascii=False) + "\n")
                log_f.write(json.dumps({"type": "chapter_done", "chapter": ch, "edits": len(records)}, ensure_ascii=False) + "\n")
                log_f.flush()
                print(f"[{completed}/{len(pending_chapters)}] 完成 {ch}（规则清洗 {rule_cnt} 处，AI 校对 {llm_cnt} 处）")

    if not args.dry_run:
        write_epub(args.input_epub, output_epub, modified_files)
        print(f"\n已生成校对版 EPUB：{output_epub}")
    else:
        print("\n[Dry-Run 模式] 未生成新 EPUB，请先查看校对日志。")

    print(
        f"校对日志：{log_path}\n"
        f"统计：规则清洗 {total_rule_edits} 处，AI 校对 {total_llm_edits} 处，失败章节 {len(failed_chapters)} 个。"
    )
    if failed_chapters:
        sys.exit(2)


if __name__ == "__main__":
    main()