#!/usr/bin/env python3
"""
EPUB 中文小说清洗与原生 Agent 校对工具（extract + apply 模式，免 API Key）
适用于 OpenCode / Antigravity (agy) Skill 或独立命令行运行。

核心设计：
- extract: 严格按 OPF spine 解析正文 XHTML/HTML（支持转义路径与元数据目录页识别），
           保留 U+FFFD 缺字与语义零宽/方向控制字符，默认将广告正则命中记录为待确认候选
           （不自动删除），输出 manifest.json、extract.log.jsonl、带稳定节点编号的
           chapters/*.txt（长章可按字符预算切片并附相邻只读上下文）以及 edits/ 目录。
- apply:   与 --dry-run 共用同一套严格校验与回写流水线：验证源 EPUB SHA-256、
           支持旧清单检测与保护、在单份原始节点快照上预定位并拦截重复/重叠/连锁/越界编辑、
           校验改写幅度和受影响 XHTML 结构与 XML 良构性，最后经临时文件校验后原子发布。

依赖：
    pip install beautifulsoup4
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import posixpath
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

try:
    from bs4 import BeautifulSoup, Comment, Doctype, NavigableString, ProcessingInstruction, Tag
except ImportError:
    print(
        "缺少依赖 beautifulsoup4，请先安装：pip install beautifulsoup4",
        file=sys.stderr,
    )
    sys.exit(1)


MANIFEST_VERSION = 2
VALID_MODES = ("both", "proofread", "ads-only")
DEFAULT_CHUNK_CHARS = 6000
BLOCK_TAGS = ("p", "h1", "h2", "h3", "h4")
SKIP_PARENT_TAGS = ("script", "style", "rt", "rp")

# 仅自动清理确认无文本语义的零宽空格与正文内残余 BOM。
# 明确保留：
# - U+FFFD ()：作为缺字疑点保留，供核对
# - U+200C/U+200D (ZWNJ/ZWJ)：语义连接符
# - U+200E/U+200F, U+202A-U+202E, U+2066-U+2069, U+061C：方向控制字符
SAFE_STRIP_CHARS_RE = re.compile(r"[\u200b\ufeff]")

# 在章节纯文本展示中转为 \uXXXX 以便模型直观核对的隐形/控制字符
VISIBLE_ESCAPE_CHARS = (
    set(range(0x200B, 0x2010))
    | set(range(0x202A, 0x202F))
    | set(range(0x2066, 0x206A))
    | {0x061C, 0xFEFF}
)

# 独立站点推广/导航条正则（默认仅生成待确认候选，绝不自动删除）
_SITE_NAMES = r"(?:新)?(?:笔趣阁|顶点小说|飘天文学|奇书网|八一中文网|uu看书|69书吧|起点中文网|晋江文学城|纵横中文网)"
_PROMO_WORDS = r"(?:最新章节|无弹窗|免费阅读|全文阅读|最快更新|精彩小说|手机版|永久域名|永久地址|本站域名|本站网址|请记住本站|一秒记住|记住本站|天才一秒记住|手机阅读请访问|首发|点击下一页|章节报错)"
_DOMAIN_OR_URL = r"(?:https?://\S+|www\.[A-Za-z0-9\-]+\.[A-Za-z]{2,}(?:/\S*)?|\b[A-Za-z0-9\-]+\.(?:com|net|cc|org|vip|info|la|tw|me|top|xyz|app)\b)"
_NAV_TOKENS = r"(?:投推荐票|求月票|求推荐票|求收藏|求订阅|求打赏|求鲜花|加入书签|上一章|下一章|返回目录|点击下一页|目录|书签)"

AD_CANDIDATE_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    (
        "独立域名/网址推广句",
        re.compile(
            rf"^[【\[\(（]?\s*(?:{_PROMO_WORDS}|{_SITE_NAMES}|本章未完).*?{_DOMAIN_OR_URL}.*$",
            re.IGNORECASE,
        ),
    ),
    (
        "独立站点推广横幅",
        re.compile(
            rf"^[【\[\(（]?\s*(?:(?:请记住本站域名|本站网址|永久域名|永久地址|手机阅读请访问|天才一秒记住|一秒记住|记住本站|本章未完[，,]点击下一页|章节报错)|{_SITE_NAMES}\s*(?:[【\[\(（]|——|--|[-:：|，,])\s*(?:提醒您|为您|{_PROMO_WORDS})).*$",
            re.IGNORECASE,
        ),
    ),
    (
        "独立站点推广句",
        re.compile(
            rf"^[【\[\(（]?\s*{_SITE_NAMES}\s*[^。！？!?“”「」『』]{{0,24}}{_PROMO_WORDS}[^“”「」『』]{{0,30}}$",
            re.IGNORECASE,
        ),
    ),
    (
        "独立求票/导航条",
        re.compile(
            rf"^[【\[\(（\s]*(?:(?:请|各位|读者|书友)?{_NAV_TOKENS}[！!。，,、\s|/\-\[\]【】（）()]*){{1,6}}$"
        ),
    ),
]

XML_ENCODING_RE = re.compile(rb"^\s*<\?xml[^>]*encoding\s*=\s*['\"]([^'\"]+)['\"]", re.IGNORECASE)
XML_DECL_STR_RE = re.compile(r"^(\s*<\?xml[^>]*?\?>)")
XML_DECL_ENC_RE = re.compile(r"(encoding\s*=\s*['\"])([^'\"]+)(['\"])", re.IGNORECASE)
META_CHARSET_BYTES_RE = re.compile(rb"<meta[^>]+charset\s*=\s*['\"]?([A-Za-z0-9_\-]+)", re.IGNORECASE)


class ProofreadError(RuntimeError):
    """致命错误（EXIT 1）：输入/结构/解码/哈希/打包失败。"""


class EpubStructureError(ProofreadError):
    """EPUB container.xml / OPF / spine 结构错误。"""


class ChapterDecodeError(ProofreadError):
    """章节字节解码失败，拒绝以替换字符继续回写。"""


class ValidationFailedError(RuntimeError):
    """校验未通过（EXIT 2）：缺章、JSON 无效、定位失败、冲突或 XHTML 回验失败。"""


@dataclass
class EditRecord:
    chapter: str
    node_id: int
    paragraph_id: int
    orig: str
    fixed: str
    reason: str
    source: str  # "rule" | "agent" | "ad"
    candidate_id: Optional[str] = None
    approved: Optional[bool] = None


@dataclass
class NodeInfo:
    node_id: int
    paragraph_id: int
    node: NavigableString
    raw_text: str


@dataclass
class BlockInfo:
    paragraph_id: int
    tag_name: str
    node_ids: List[int]
    inline_tags: List[str]
    context_text: str


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write_text(path: Path, content: str, encoding: str = "utf-8") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding=encoding) as f:
            f.write(content)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def percent_decode_path(raw_path: str, context: str) -> str:
    """严格 UTF-8 解码 URL 转义路径（如 my%20chapter.xhtml），不依赖 urllib。"""
    if "%" not in raw_path:
        return raw_path
    out = bytearray()
    i = 0
    n = len(raw_path)
    while i < n:
        ch = raw_path[i]
        if ch == "%" and i + 2 < n:
            hex_part = raw_path[i + 1 : i + 3]
            if all(c in "0123456789abcdefABCDEF" for c in hex_part):
                out.append(int(hex_part, 16))
                i += 3
                continue
        out.extend(ch.encode("utf-8"))
        i += 1
    try:
        return out.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise EpubStructureError(f"{context} 路径包含无法按 UTF-8 解码的转义字节：{raw_path} ({exc})") from exc


def resolve_archive_href(base_dir: str, href: str, context: str) -> Tuple[str, str]:
    """解析 OPF/container 相对路径，返回 (percent-decoded 规范路径, raw 规范路径)。"""
    clean_href = href.split("#", 1)[0].strip()
    if not clean_href:
        raise EpubStructureError(f"{context} 的 href 为空")
    if clean_href.startswith("/") or re.match(r"^[A-Za-z][A-Za-z0-9+.\-]*:", clean_href):
        raise EpubStructureError(f"{context} 引用了非包内相对路径：{href}")

    decoded_href = percent_decode_path(clean_href, context)
    decoded_norm = posixpath.normpath(posixpath.join(base_dir, decoded_href))
    raw_norm = posixpath.normpath(posixpath.join(base_dir, clean_href))
    if decoded_norm.startswith("..") or decoded_norm.startswith("/") or raw_norm.startswith(".."):
        raise EpubStructureError(f"{context} 路径越界：{href}")
    if decoded_norm == ".":
        raise EpubStructureError(f"{context} 路径无效：{href}")
    return decoded_norm, raw_norm


def parse_exclude_patterns(raw: str) -> List[str]:
    if not raw:
        return []
    return [p.strip().lower() for p in raw.split(",") if p.strip()]


def is_excluded(chapter_path: str, exclude_patterns: List[str]) -> bool:
    if not exclude_patterns:
        return False
    lower_path = chapter_path.lower()
    lower_name = posixpath.basename(lower_path)
    return any(pat in lower_name or pat in lower_path for pat in exclude_patterns)


def is_html_item(href: str, media_type: str) -> bool:
    mtype = media_type.lower().strip()
    return mtype in ("application/xhtml+xml", "text/html") or href.lower().endswith(
        (".xhtml", ".html", ".htm")
    )


def parse_epub_spine(
    zf: zipfile.ZipFile,
    exclude_patterns: Optional[List[str]] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]], List[str]]:
    """
    严格解析 META-INF/container.xml 与 OPF spine：
    - 保留阅读顺序，正确处理 my%20chapter.xhtml 等转义路径。
    - 目录页优先按 EPUB 元数据（EPUB3 properties="nav" / EPUB2 guide type="toc"）识别并跳过。
    - OPF 解析失败或 spine/manifest 引用丢失时显式抛出 EpubStructureError，绝不静默回退。
    返回 (selected_chapters, excluded_by_metadata, excluded_by_pattern)。
    """
    excludes = exclude_patterns or []
    zip_names = set(zf.namelist())

    if "META-INF/container.xml" not in zip_names:
        raise EpubStructureError("缺少 META-INF/container.xml，无法安全解析 EPUB 阅读顺序")

    try:
        container_root = ET.fromstring(zf.read("META-INF/container.xml"))
    except ET.ParseError as exc:
        raise EpubStructureError(f"META-INF/container.xml 解析失败：{exc}") from exc

    rootfile = container_root.find(".//{*}rootfile")
    if rootfile is None or not rootfile.attrib.get("full-path", "").strip():
        raise EpubStructureError("META-INF/container.xml 中缺少有效的 rootfile/@full-path")

    opf_decoded, opf_raw = resolve_archive_href("", rootfile.attrib["full-path"], "container.xml rootfile")
    if opf_decoded in zip_names:
        opf_path = opf_decoded
    elif opf_raw in zip_names:
        opf_path = opf_raw
    else:
        raise EpubStructureError(f"OPF 文件不存在：{opf_decoded}（原始引用：{rootfile.attrib['full-path']}）")

    try:
        opf_root = ET.fromstring(zf.read(opf_path))
    except ET.ParseError as exc:
        raise EpubStructureError(f"OPF 文件解析失败（{opf_path}）：{exc}") from exc

    opf_dir = posixpath.dirname(opf_path)

    manifest_items: Dict[str, Dict[str, Any]] = {}
    for item in opf_root.findall(".//{*}manifest/{*}item"):
        item_id = item.attrib.get("id", "").strip()
        href = item.attrib.get("href", "").strip()
        media_type = item.attrib.get("media-type", "").strip()
        props = set(item.attrib.get("properties", "").split())
        if not item_id or not href:
            raise EpubStructureError(f"OPF manifest 存在缺少 id 或 href 的条目（{opf_path}）")
        decoded_path, raw_path = resolve_archive_href(opf_dir, href, f"manifest item '{item_id}'")
        manifest_items[item_id] = {
            "id": item_id,
            "href": href,
            "decoded_path": decoded_path,
            "raw_path": raw_path,
            "media_type": media_type,
            "properties": props,
        }

    guide_toc_paths: Set[str] = set()
    for ref in opf_root.findall(".//{*}guide/{*}reference"):
        ref_type = ref.attrib.get("type", "").strip().lower()
        ref_href = ref.attrib.get("href", "").strip()
        if ref_type == "toc" and ref_href:
            dec_p, raw_p = resolve_archive_href(opf_dir, ref_href, "guide reference toc")
            guide_toc_paths.add(dec_p)
            guide_toc_paths.add(raw_p)

    spine_el = opf_root.find(".//{*}spine")
    if spine_el is None:
        raise EpubStructureError(f"OPF 缺少 <spine> 元素（{opf_path}）")

    itemrefs = spine_el.findall("./{*}itemref")
    if not itemrefs:
        raise EpubStructureError(f"OPF <spine> 中没有任何 <itemref> 条目（{opf_path}）")

    selected: List[Dict[str, Any]] = []
    excluded_by_metadata: List[Dict[str, str]] = []
    excluded_by_pattern: List[str] = []
    seen_paths: Set[str] = set()

    for itemref in itemrefs:
        idref = itemref.attrib.get("idref", "").strip()
        if not idref:
            raise EpubStructureError(f"OPF <spine> 存在空 idref（{opf_path}）")
        if idref not in manifest_items:
            raise EpubStructureError(f"OPF <spine> 引用的 idref='{idref}' 在 <manifest> 中不存在")

        entry = manifest_items[idref]
        if entry["decoded_path"] in zip_names:
            archive_path = entry["decoded_path"]
        elif entry["raw_path"] in zip_names:
            archive_path = entry["raw_path"]
        else:
            raise EpubStructureError(
                f"OPF <spine> 引用的章节文件丢失：idref='{idref}', href='{entry['href']}', 解析路径='{entry['decoded_path']}'"
            )

        if not is_html_item(archive_path, entry["media_type"]):
            continue
        if archive_path in seen_paths:
            continue
        seen_paths.add(archive_path)

        if "nav" in entry["properties"]:
            excluded_by_metadata.append({"chapter_path": archive_path, "reason": "EPUB3 properties=nav 目录页"})
            continue
        if archive_path in guide_toc_paths or entry["decoded_path"] in guide_toc_paths:
            excluded_by_metadata.append({"chapter_path": archive_path, "reason": "EPUB2 guide type=toc 目录页"})
            continue
        if is_excluded(archive_path, excludes):
            excluded_by_pattern.append(archive_path)
            continue

        selected.append(
            {
                "chapter_path": archive_path,
                "idref": idref,
                "linear": itemref.attrib.get("linear", "yes").strip().lower() != "no",
            }
        )

    return selected, excluded_by_metadata, excluded_by_pattern


def _detect_declared_encoding(raw_bytes: bytes) -> Optional[str]:
    m = XML_ENCODING_RE.match(raw_bytes[:256])
    if m:
        return m.group(1).decode("ascii", errors="ignore").strip()
    m2 = META_CHARSET_BYTES_RE.search(raw_bytes[:2048])
    if m2:
        return m2.group(1).decode("ascii", errors="ignore").strip()
    return None


def decode_xhtml_strict(raw_bytes: bytes, chapter_path: str) -> Tuple[str, str, str]:
    """
    严格解码 XHTML（绝不使用 errors='replace' 或 'ignore'）。
    返回 (decoded_text, xml_decl, detected_encoding)。
    """
    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        candidates = ["utf-8-sig"]
    elif raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        candidates = ["utf-16"]
    else:
        declared = _detect_declared_encoding(raw_bytes)
        if declared:
            lower = declared.lower()
            candidates = [declared]
            if lower in ("gb2312", "gbk"):
                candidates.append("gb18030")
        else:
            candidates = ["utf-8"]

    last_err: Optional[Exception] = None
    for enc in candidates:
        try:
            text = raw_bytes.decode(enc, errors="strict")
            decl_match = XML_DECL_STR_RE.match(text.lstrip("\ufeff"))
            xml_decl = decl_match.group(1) if decl_match else ""
            return text, xml_decl, enc
        except (UnicodeDecodeError, LookupError) as exc:
            last_err = exc

    raise ChapterDecodeError(
        f"章节解码失败：{chapter_path}（尝试编码：{', '.join(candidates)}；原因：{last_err}）。"
        "请先修正源章节编码，工具拒绝使用替换字符继续回写。"
    )


def format_visible_json_str(text: str) -> str:
    """保留中文可读性的同时，将换行/制表符及语义零宽/方向控制字符转为可见转义。"""
    encoded = json.dumps(text, ensure_ascii=False)
    # 仅将目标隐形/控制字符转为 \uXXXX，保持普通中文与标点直观可读
    out_chars: List[str] = []
    for ch in encoded:
        cp = ord(ch)
        if cp in VISIBLE_ESCAPE_CHARS:
            out_chars.append(f"\\u{cp:04x}")
        else:
            out_chars.append(ch)
    return "".join(out_chars)


def _is_xml_well_formed(raw_bytes_or_text: bytes | str) -> bool:
    try:
        if isinstance(raw_bytes_or_text, str):
            data = XML_DECL_ENC_RE.sub(r"\1utf-8\3", raw_bytes_or_text, count=1).encode("utf-8")
        else:
            data = raw_bytes_or_text
        ET.fromstring(data)
        return True
    except (ET.ParseError, ValueError):
        return False


def _render_block_context(block: Tag) -> Tuple[str, List[str]]:
    """生成带内联标签提示的段落完整上下文，帮助模型识别跨标签错误。"""
    parts: List[str] = []
    inline_tags: List[str] = []

    def walk(el: Any) -> None:
        for child in el.children:
            if type(child) is NavigableString:
                parts.append(str(child))
            elif isinstance(child, Tag):
                if child.name in ("script", "style"):
                    continue
                if child.name not in inline_tags:
                    inline_tags.append(child.name)
                if child.name == "br":
                    parts.append("<br/>")
                elif child.name == "rt":
                    parts.append(f"<rt>{child.get_text()}</rt>")
                elif child.name == "rp":
                    continue
                else:
                    parts.append(f"<{child.name}>")
                    walk(child)
                    parts.append(f"</{child.name}>")

    walk(block)
    return "".join(parts), inline_tags


def extract_blocks_and_nodes(soup: BeautifulSoup) -> Tuple[List[BlockInfo], List[NodeInfo]]:
    """
    提取 <body> 内 <p>、<h1>–<h4> 的段落结构与可编辑文本节点。
    严格使用 `type(child) is NavigableString` 以跳过 Comment/CData/ProcessingInstruction。
    """
    body = soup.find("body")
    if body is None:
        return [], []

    blocks: List[BlockInfo] = []
    nodes: List[NodeInfo] = []
    seen_node_ids: Set[int] = set()
    next_nid = 0
    next_pid = 0

    for tag in body.find_all(list(BLOCK_TAGS)):
        # 避免极少数畸形嵌套重复遍历
        if any(parent.name in BLOCK_TAGS for parent in tag.parents if parent is not body):
            continue

        block_node_ids: List[int] = []
        for child in tag.descendants:
            if type(child) is not NavigableString:
                continue
            if id(child) in seen_node_ids:
                continue
            if any(p.name in SKIP_PARENT_TAGS for p in child.parents if p is not body):
                continue
            raw_text = str(child)
            if not raw_text.strip():
                continue
            seen_node_ids.add(id(child))
            nodes.append(NodeInfo(node_id=next_nid, paragraph_id=next_pid, node=child, raw_text=raw_text))
            block_node_ids.append(next_nid)
            next_nid += 1

        if block_node_ids:
            ctx_text, inline_tags = _render_block_context(tag)
            blocks.append(
                BlockInfo(
                    paragraph_id=next_pid,
                    tag_name=tag.name,
                    node_ids=block_node_ids,
                    inline_tags=inline_tags,
                    context_text=ctx_text,
                )
            )
            next_pid += 1

    return blocks, nodes


def apply_safe_rule_cleanup(
    chapter_path: str,
    nodes: List[NodeInfo],
) -> List[EditRecord]:
    """仅清理无语义的 U+200B 与正文残余 U+FEFF，保留 U+FFFD 与语义连接/方向控制字符。"""
    records: List[EditRecord] = []
    for ni in nodes:
        cleaned = SAFE_STRIP_CHARS_RE.sub("", ni.raw_text)
        if cleaned != ni.raw_text:
            records.append(
                EditRecord(
                    chapter=chapter_path,
                    node_id=ni.node_id,
                    paragraph_id=ni.paragraph_id,
                    orig=ni.raw_text,
                    fixed=cleaned,
                    reason="规则清除无语义隐形字符（U+200B/U+FEFF）",
                    source="rule",
                )
            )
            new_ns = NavigableString(cleaned)
            ni.node.replace_with(new_ns)
            ni.node = new_ns
            ni.raw_text = cleaned
    return records


def match_ad_candidate(text: str) -> Optional[str]:
    stripped = text.strip()
    if not stripped:
        return None
    for reason, pat in AD_CANDIDATE_PATTERNS:
        if pat.match(stripped):
            return reason
    return None


def scan_ad_candidates(
    base_name: str,
    chapter_path: str,
    blocks: List[BlockInfo],
    nodes: List[NodeInfo],
) -> List[Dict[str, Any]]:
    """扫描独立站点推广/导航条广告，仅生成待确认候选清单（不删除任何内容）。"""
    node_map = {ni.node_id: ni for ni in nodes}
    candidates: List[Dict[str, Any]] = []
    seq = 1

    for blk in blocks:
        if len(blk.node_ids) == 1:
            ni = node_map[blk.node_ids[0]]
            reason = match_ad_candidate(ni.raw_text)
            if reason:
                candidates.append(
                    {
                        "candidate_id": f"{base_name}:ad{seq}",
                        "chapter": chapter_path,
                        "scope": "node",
                        "node_id": ni.node_id,
                        "node_ids": [ni.node_id],
                        "paragraph_id": blk.paragraph_id,
                        "crosses_inline": False,
                        "orig": ni.raw_text,
                        "reason": reason,
                        "status": "pending",
                    }
                )
                seq += 1
        else:
            joined = "".join(node_map[nid].raw_text for nid in blk.node_ids)
            reason = match_ad_candidate(joined)
            if reason:
                candidates.append(
                    {
                        "candidate_id": f"{base_name}:ad{seq}",
                        "chapter": chapter_path,
                        "scope": "paragraph",
                        "node_id": None,
                        "node_ids": list(blk.node_ids),
                        "paragraph_id": blk.paragraph_id,
                        "crosses_inline": True,
                        "orig": joined,
                        "reason": f"{reason}（跨内联标签，需人工核对后按节点处理）",
                        "status": "pending",
                    }
                )
                seq += 1
    return candidates


def scan_replacement_char_suspects(
    chapter_path: str,
    nodes: List[NodeInfo],
) -> List[Dict[str, Any]]:
    """检出 U+FFFD () 并作为待核对缺字疑点保留。"""
    suspects: List[Dict[str, Any]] = []
    for ni in nodes:
        cnt = ni.raw_text.count("\ufffd")
        if cnt:
            suspects.append(
                {
                    "chapter": chapter_path,
                    "kind": "replacement_char",
                    "node_id": ni.node_id,
                    "paragraph_id": ni.paragraph_id,
                    "count": cnt,
                    "text": ni.raw_text,
                    "reason": f"包含 {cnt} 处替换字符 （U+FFFD），疑似缺字/解码异常，已原样保留待核对",
                }
            )
    return suspects


def split_blocks_into_chunks(
    blocks: List[BlockInfo],
    node_map: Dict[int, NodeInfo],
    chunk_chars: int,
) -> List[List[BlockInfo]]:
    """按段落边界与字符预算切分章节（chunk_chars <= 0 表示整章单文件）。"""
    if chunk_chars <= 0 or not blocks:
        return [blocks] if blocks else [[]]

    chunks: List[List[BlockInfo]] = []
    current: List[BlockInfo] = []
    cur_len = 0
    for blk in blocks:
        blk_len = sum(len(node_map[nid].raw_text) for nid in blk.node_ids)
        if current and cur_len + blk_len > chunk_chars:
            chunks.append(current)
            current = []
            cur_len = 0
        current.append(blk)
        cur_len += blk_len
    if current:
        chunks.append(current)
    return chunks


def _format_block_lines(
    blk: BlockInfo,
    node_map: Dict[int, NodeInfo],
    ad_by_pid: Dict[int, List[Dict[str, Any]]],
    suspect_by_nid: Dict[int, List[Dict[str, Any]]],
    readonly: bool = False,
) -> List[str]:
    lines: List[str] = []
    tag_hint = f" (含内联标签: {', '.join(f'<{t}>' for t in blk.inline_tags)})" if blk.inline_tags else ""
    prefix = "[只读参考] " if readonly else ""
    lines.append(f"=== {prefix}[P{blk.paragraph_id}] <{blk.tag_name}>{tag_hint} ===")

    if len(blk.node_ids) > 1 or blk.inline_tags:
        lines.append(f"CONTEXT: {format_visible_json_str(blk.context_text)}")

    for nid in blk.node_ids:
        ni = node_map[nid]
        label = f"RO-N{nid}" if readonly else f"N{nid}"
        lines.append(f"[{label}] {format_visible_json_str(ni.raw_text)}")
        if not readonly and nid in suspect_by_nid:
            for sp in suspect_by_nid[nid]:
                lines.append(f"  [疑点: {sp['reason']}]")

    if not readonly and blk.paragraph_id in ad_by_pid:
        for ad in ad_by_pid[blk.paragraph_id]:
            lines.append(
                f"  [广告候选 {ad['candidate_id']}: {ad['reason']} | 仅在用户明确批准后用 approved:true 删除]"
            )
    return lines


def render_chunk_text(
    chapter_path: str,
    part_idx: int,
    part_total: int,
    chunk_blocks: List[BlockInfo],
    prev_ctx_blocks: List[BlockInfo],
    next_ctx_blocks: List[BlockInfo],
    node_map: Dict[int, NodeInfo],
    ad_candidates: List[Dict[str, Any]],
    suspects: List[Dict[str, Any]],
) -> str:
    ad_by_pid: Dict[int, List[Dict[str, Any]]] = {}
    for ad in ad_candidates:
        ad_by_pid.setdefault(ad["paragraph_id"], []).append(ad)
    suspect_by_nid: Dict[int, List[Dict[str, Any]]] = {}
    for sp in suspects:
        suspect_by_nid.setdefault(sp["node_id"], []).append(sp)

    header = [
        f"# 章节：{chapter_path}" + (f" (分片 {part_idx}/{part_total})" if part_total > 1 else ""),
        "# 说明：仅提交 [N<id>] 节点的编辑到 edits JSON 的 \"id\": <id>；[只读参考] 段落仅供上下文理解，勿提交编辑。",
        "# 文本以 JSON 字符串格式展示，\\n/\\t/\\uXXXX 均对应节点原文；若错误跨内联标签，请写入 suspects 而非 edits。",
        "",
    ]
    lines: List[str] = list(header)

    if prev_ctx_blocks:
        lines.append("# --- 只读上文参考（勿编辑） ---")
        for blk in prev_ctx_blocks:
            lines.extend(_format_block_lines(blk, node_map, ad_by_pid, suspect_by_nid, readonly=True))
        lines.append("")

    if part_total > 1:
        lines.append("# --- 可校对正文 ---")
    for blk in chunk_blocks:
        lines.extend(_format_block_lines(blk, node_map, ad_by_pid, suspect_by_nid, readonly=False))
        lines.append("")

    if next_ctx_blocks:
        lines.append("# --- 只读下文参考（勿编辑） ---")
        for blk in next_ctx_blocks:
            lines.extend(_format_block_lines(blk, node_map, ad_by_pid, suspect_by_nid, readonly=True))
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def validate_edit_length(
    orig: str,
    fixed: str,
    node_text: str,
    is_approved_ad: bool,
) -> Tuple[bool, str]:
    """
    校验局部修改幅度：
    - 已明确批准的广告候选删除（fixed == ""）跳过长度比例限制。
    - 允许语境明确的单字/双字补漏或删重（短片段 len(orig) <= 6 且 |Δlen| <= 2）。
    - 拦截大跨度扩写/删减与低相似度整句/整段重写。
    """
    if is_approved_ad:
        return True, ""

    len_orig = len(orig)
    len_fixed = len(fixed)
    delta = abs(len_fixed - len_orig)
    ratio = len_fixed / len_orig

    if len_fixed == 0:
        if len_orig <= 2 and len(node_text) > len_orig:
            return True, ""
        return False, "普通纠错不允许整段或长片段清空；若确属广告删除，需命中候选并标记 approved: true"

    # 短片段补漏字/删重字放行（例如 "门" -> "门口"、"他门" -> "他开门"、"他他他" -> "他"）
    if len_orig <= 6 and delta <= 2:
        return True, ""

    if ratio < 0.5 or ratio > 1.8:
        return False, f"长度变化比例异常 ({ratio:.2f}，允许范围 0.50–1.80)"

    if len_orig >= 20 and delta > 8:
        return False, f"修改长度差过大 (Δ={delta}，疑似整句/整段重写)"

    if len_orig >= 12:
        sim = difflib.SequenceMatcher(None, orig, fixed).ratio()
        if sim < 0.6:
            return False, f"修改前后相似度过低 ({sim:.2f}，疑似整句/整段重写)"

    return True, ""


def find_all_occurrences(haystack: str, needle: str) -> List[int]:
    positions: List[int] = []
    start = 0
    while True:
        idx = haystack.find(needle, start)
        if idx == -1:
            break
        positions.append(idx)
        start = idx + 1
    return positions


def validate_and_plan_chapter_edits(
    chapter_path: str,
    snapshots: Dict[int, str],
    submitted_items: List[Tuple[str, Optional[Set[int]], int, Any]],
    ad_candidates: List[Dict[str, Any]],
    mode: str,
) -> Tuple[List[Tuple[int, int, int, str, EditRecord]], List[Dict[str, Any]]]:
    """
    在同一份原始节点快照上预先定位所有编辑：
    - 拦截重复匹配（orig 在节点快照内出现 >= 2 次）
    - 拦截依赖前一条修改结果的连锁编辑（快照中找不到 orig）
    - 拦截同节点重叠修改（双向全部拒绝）
    - 拦截分片越界（编辑了只读上下文节点）
    - 拦截未获明确批准的广告删除或 proofread 模式下的广告删除
    返回 (planned_ops, rejected)。
    """
    ad_by_cid = {c["candidate_id"]: c for c in ad_candidates}
    ad_node_by_key: Dict[Tuple[int, str], Dict[str, Any]] = {}
    for c in ad_candidates:
        if c.get("scope") == "node" and isinstance(c.get("node_id"), int):
            ad_node_by_key[(c["node_id"], c["orig"])] = c

    located_by_node: Dict[int, List[Tuple[int, int, int, str, EditRecord, str]]] = {}
    rejected: List[Dict[str, Any]] = []

    def reject(src_file: str, edit_idx: int, edit: Any, why: str) -> None:
        rejected.append(
            {
                "chapter": chapter_path,
                "edits_file": src_file,
                "edit_index": edit_idx,
                "edit": edit,
                "why": why,
            }
        )

    for src_file, allowed_nids, edit_idx, edit in submitted_items:
        if not isinstance(edit, dict):
            reject(src_file, edit_idx, edit, "edit 条目不是 JSON 对象")
            continue

        nid = edit.get("id")
        orig = edit.get("orig")
        fixed = edit.get("fixed")
        reason = str(edit.get("reason", "校对"))
        approved = edit.get("approved") is True
        candidate_id = edit.get("candidate_id")
        is_ad_marked = edit.get("source") == "ad" or edit.get("action") == "delete_ad" or bool(candidate_id)

        if isinstance(nid, bool) or not isinstance(nid, int) or nid not in snapshots:
            reject(src_file, edit_idx, edit, f"无效节点编号 id={nid}")
            continue
        if allowed_nids is not None and nid not in allowed_nids:
            reject(src_file, edit_idx, edit, f"节点 id={nid} 不属于当前分片（可能是只读上下文段落）")
            continue
        if not isinstance(orig, str) or not isinstance(fixed, str):
            reject(src_file, edit_idx, edit, "orig 或 fixed 缺失或不是字符串")
            continue
        if not orig:
            reject(src_file, edit_idx, edit, "orig 为空")
            continue
        if orig == fixed:
            reject(src_file, edit_idx, edit, "orig 与 fixed 相同")
            continue

        is_approved_ad = False
        matched_cid: Optional[str] = None
        if is_ad_marked or (approved and fixed == ""):
            if mode == "proofread":
                reject(src_file, edit_idx, edit, "当前为 proofread 只纠错模式，已禁用广告删除")
                continue
            if not approved:
                reject(src_file, edit_idx, edit, "广告候选未获明确批准（须设置 approved: true）")
                continue

            cand: Optional[Dict[str, Any]] = None
            if isinstance(candidate_id, str) and candidate_id in ad_by_cid:
                cand = ad_by_cid[candidate_id]
                if cand.get("crosses_inline"):
                    reject(
                        src_file,
                        edit_idx,
                        edit,
                        f"广告候选 {candidate_id} 跨内联标签，请人工核对并按具体单节点处理（不得整段跨标签删除）",
                    )
                    continue
                if cand.get("node_id") != nid or orig != cand.get("orig"):
                    reject(
                        src_file,
                        edit_idx,
                        edit,
                        f"广告批准项与候选 {candidate_id} 的节点或原文不匹配",
                    )
                    continue
            elif (nid, orig) in ad_node_by_key:
                cand = ad_node_by_key[(nid, orig)]
            elif edit.get("action") == "delete_ad":
                cand = None
            else:
                reject(src_file, edit_idx, edit, "未找到对应的已记录广告候选（如需手动删广告请核对 candidate_id 或注明 action: delete_ad）")
                continue

            if fixed != "":
                reject(src_file, edit_idx, edit, "广告候选批准删除的 fixed 应为空字符串 \"\"")
                continue
            is_approved_ad = True
            matched_cid = cand["candidate_id"] if cand else None

        if mode == "ads-only" and not is_approved_ad:
            reject(src_file, edit_idx, edit, "当前为 ads-only 只去广告模式，不应用普通正文纠错修改")
            continue

        snap = snapshots[nid]
        hits = find_all_occurrences(snap, orig)
        if not hits:
            extra_hint = "；若错误跨内联标签，请记录到 suspects 而非 edits" if ("<" in orig and ">" in orig) else ""
            reject(
                src_file,
                edit_idx,
                edit,
                f"orig 未在原始节点快照中精确匹配（可能不存在、文本已变动，或依赖前一条修改结果）{extra_hint}",
            )
            continue
        if len(hits) > 1:
            reject(
                src_file,
                edit_idx,
                edit,
                f"orig 在节点 {nid} 内重复出现 {len(hits)} 次，请提交更长、唯一匹配的片段",
            )
            continue

        ok_len, why_len = validate_edit_length(orig, fixed, snap, is_approved_ad=is_approved_ad)
        if not ok_len:
            reject(src_file, edit_idx, edit, why_len)
            continue

        start = hits[0]
        end = start + len(orig)
        rec = EditRecord(
            chapter=chapter_path,
            node_id=nid,
            paragraph_id=-1,  # 调用方回填
            orig=orig,
            fixed=fixed,
            reason=reason,
            source="ad" if is_approved_ad else "agent",
            candidate_id=matched_cid,
            approved=True if is_approved_ad else None,
        )
        located_by_node.setdefault(nid, []).append((start, end, edit_idx, src_file, rec, json.dumps(edit, ensure_ascii=False)))

    # 检查同节点重叠修改：若两项区间重叠，双方均拦截（每个冲突条目仅记录一次）
    planned: List[Tuple[int, int, int, str, EditRecord]] = []
    for nid, ops in located_by_node.items():
        ops_sorted = sorted(ops, key=lambda x: (x[0], x[1]))
        bad_reasons: Dict[int, List[str]] = {}
        for i in range(len(ops_sorted)):
            s1, e1, idx1, f1, r1, _ = ops_sorted[i]
            for j in range(i + 1, len(ops_sorted)):
                s2, e2, idx2, f2, r2, _ = ops_sorted[j]
                if s2 < e1:
                    bad_reasons.setdefault(i, []).append(f"与 {f2}[{idx2}] '{r2.orig}' 重叠")
                    bad_reasons.setdefault(j, []).append(f"与 {f1}[{idx1}] '{r1.orig}' 重叠")
                else:
                    break
        for i, (s, e, idx_i, f_i, rec, _) in enumerate(ops_sorted):
            if i in bad_reasons:
                msg = f"节点 {nid} 修改区间冲突：" + "；".join(bad_reasons[i])
                reject(f_i, idx_i, {"id": nid, "orig": rec.orig, "fixed": rec.fixed}, msg)
            else:
                planned.append((nid, s, e, rec.fixed, rec))

    return planned, rejected


def apply_planned_edits_to_nodes(
    nodes: List[NodeInfo],
    planned: List[Tuple[int, int, int, str, EditRecord]],
) -> List[EditRecord]:
    """按原始快照偏移逆序同时应用全部无冲突编辑。"""
    node_map = {ni.node_id: ni for ni in nodes}
    by_node: Dict[int, List[Tuple[int, int, str, EditRecord]]] = {}
    for nid, s, e, fixed, rec in planned:
        rec.paragraph_id = node_map[nid].paragraph_id
        by_node.setdefault(nid, []).append((s, e, fixed, rec))

    applied: List[EditRecord] = []
    for nid, ops in by_node.items():
        ni = node_map[nid]
        text = ni.raw_text
        for s, e, fixed, rec in sorted(ops, key=lambda x: x[0], reverse=True):
            text = text[:s] + fixed + text[e:]
            applied.append(rec)
        new_ns = NavigableString(text)
        ni.node.replace_with(new_ns)
        ni.node = new_ns
        ni.raw_text = text

    applied.sort(key=lambda r: (r.node_id, r.paragraph_id))
    return applied


def _structure_signature(soup: BeautifulSoup) -> List[Tuple[str, Tuple[Tuple[str, str], ...]]]:
    sig: List[Tuple[str, Tuple[Tuple[str, str], ...]]] = []
    for tag in soup.find_all(True):
        attrs_norm: List[Tuple[str, str]] = []
        for k, v in sorted(tag.attrs.items()):
            # 允许重编码为 UTF-8 时 <meta charset> / <meta http-equiv="Content-Type" content="..."> 声明同步更新
            if tag.name == "meta" and (
                k.lower() == "charset"
                or (k.lower() == "content" and str(tag.attrs.get("http-equiv", "")).lower() == "content-type")
            ):
                continue
            val = " ".join(v) if isinstance(v, list) else str(v)
            attrs_norm.append((k, val))
        sig.append((tag.name, tuple(attrs_norm)))
    return sig


def normalize_utf8_declarations(soup: BeautifulSoup, output_html: str, xml_decl: str) -> str:
    """回写字节为 UTF-8 时，同步更新 XML 声明与 meta charset 声明。"""
    result = output_html
    if xml_decl and not result.lstrip().startswith("<?xml"):
        result = xml_decl + result
    m = XML_DECL_STR_RE.match(result)
    if m:
        decl = m.group(1)
        new_decl = XML_DECL_ENC_RE.sub(r"\1utf-8\3", decl)
        result = new_decl + result[m.end() :]
    return result


def update_meta_charset_in_soup(soup: BeautifulSoup) -> None:
    for meta in soup.find_all("meta"):
        if "charset" in meta.attrs:
            meta["charset"] = "utf-8"
        elif meta.get("http-equiv", "").lower() == "content-type" and "content" in meta.attrs:
            content = str(meta["content"])
            new_content = re.sub(r"charset\s*=\s*[A-Za-z0-9_\-]+", "charset=utf-8", content, flags=re.IGNORECASE)
            meta["content"] = new_content


def validate_modified_xhtml(
    chapter_path: str,
    orig_text: str,
    orig_soup: BeautifulSoup,
    new_bytes: bytes,
) -> Optional[str]:
    """回验修改后的 XHTML：结构/属性/链接一致，且源为良构 XML 时输出也必须良构。"""
    try:
        new_text = new_bytes.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        return f"输出章节 UTF-8 编码异常：{chapter_path} ({exc})"

    new_soup = BeautifulSoup(new_text, "html.parser")
    orig_sig = _structure_signature(orig_soup)
    new_sig = _structure_signature(new_soup)
    if orig_sig != new_sig:
        return f"修改后标签/属性/链接结构与原文不一致：{chapter_path}（原 {len(orig_sig)} 个标签，新 {len(new_sig)} 个标签）"

    if _is_xml_well_formed(orig_text):
        try:
            ET.fromstring(new_bytes)
        except (ET.ParseError, ValueError) as exc:
            return f"修改后 XHTML 未通过 XML 良构校验：{chapter_path} ({exc})"
    return None


def write_and_verify_epub_atomic(
    src_epub: Path,
    dst_epub: Path,
    modified_files: Dict[str, bytes],
) -> None:
    """
    先写入同目录临时文件，严格校验 ZIP/CRC/mimetype/条目集合与未改条目内容，
    全部通过后再 os.replace 原子发布；任何异常均清理临时文件，不留半成品。
    """
    dst_epub.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=dst_epub.parent, prefix=f".{dst_epub.stem}_", suffix=".epub.tmp")
    os.close(fd)
    tmp_path = Path(tmp_name)

    try:
        with zipfile.ZipFile(src_epub, "r") as zin, zipfile.ZipFile(
            tmp_path, "w", compression=zipfile.ZIP_DEFLATED
        ) as zout:
            src_names = zin.namelist()
            expected_mime = zin.read("mimetype") if "mimetype" in src_names else b"application/epub+zip"
            zout.writestr("mimetype", expected_mime, compress_type=zipfile.ZIP_STORED)

            for item in zin.infolist():
                if item.filename == "mimetype":
                    continue
                if item.filename in modified_files:
                    zout.writestr(
                        item.filename,
                        modified_files[item.filename],
                        compress_type=zipfile.ZIP_DEFLATED,
                    )
                else:
                    zout.writestr(item, zin.read(item.filename))

        # 回读校验临时 EPUB
        with zipfile.ZipFile(src_epub, "r") as zsrc, zipfile.ZipFile(tmp_path, "r") as zchk:
            bad = zchk.testzip()
            if bad is not None:
                raise ProofreadError(f"临时 EPUB CRC 校验失败：{bad}")

            infos = zchk.infolist()
            if not infos or infos[0].filename != "mimetype":
                raise ProofreadError("临时 EPUB 首条目不是 mimetype")
            if infos[0].compress_type != zipfile.ZIP_STORED:
                raise ProofreadError("临时 EPUB 的 mimetype 不是无压缩（ZIP_STORED）")
            if zchk.read("mimetype") != expected_mime:
                raise ProofreadError("临时 EPUB 的 mimetype 内容不一致")

            src_set = set(zsrc.namelist())
            chk_set = set(zchk.namelist())
            expected_set = src_set | {"mimetype"}
            if chk_set != expected_set or len(infos) != len(chk_set):
                raise ProofreadError("临时 EPUB 条目集合与原书不一致或存在重复条目")

            for name in src_set:
                if name == "mimetype":
                    continue
                if name in modified_files:
                    if zchk.read(name) != modified_files[name]:
                        raise ProofreadError(f"临时 EPUB 修改条目回读不一致：{name}")
                else:
                    if zchk.read(name) != zsrc.read(name):
                        raise ProofreadError(f"临时 EPUB 未修改条目内容被改动：{name}")

        os.replace(tmp_path, dst_epub)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


def resolve_extract_mode(mode: str, no_clean_ads: bool) -> Tuple[str, bool]:
    """解析工作模式并兼容旧参数 --no-clean-ads。"""
    if no_clean_ads:
        if mode == "ads-only":
            raise ProofreadError("--no-clean-ads 与 --mode ads-only 冲突；若只想去广告，请去掉 --no-clean-ads。")
        print(
            "[提示] 旧参数 --no-clean-ads 已兼容映射为 --mode proofread（关闭广告扫描/候选生成）。",
            file=sys.stderr,
        )
        return "proofread", False
    return mode, mode in ("both", "ads-only")


def check_existing_work_dir(
    work_dir: Path,
    source_sha256: str,
    mode: str,
    excludes: List[str],
    chunk_chars: int,
) -> int:
    """
    保护独立工作目录：
    - 不同书籍严禁复用同一工作目录。
    - 同书续跑（如扩大 --max-chapters）允许复用并保留全部已有 edits/*.edits.json。
    - 若 exclude/chunk_chars 改变且 edits/ 已有文件，拒绝以免编号错位。
    返回已有 edits/*.edits.json 数量。
    """
    edits_dir = work_dir / "edits"
    existing_edits = sorted(edits_dir.glob("*.edits.json")) if edits_dir.is_dir() else []
    manifest_path = work_dir / "manifest.json"
    if not manifest_path.exists():
        if existing_edits:
            raise ProofreadError(
                f"工作目录 {work_dir} 已有 {len(existing_edits)} 个编辑文件但缺少 manifest.json；请换用独立工作目录。"
            )
        return 0

    try:
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ProofreadError(f"现有 manifest.json 损坏，请换用独立工作目录：{manifest_path} ({exc})") from exc

    old_sha = old.get("source_sha256")
    if not old_sha:
        raise ProofreadError(
            f"检测到旧版清单（缺少 source_sha256）：{manifest_path}。"
            "为保护已有编辑文件，请使用新的独立工作目录重新 extract 后再迁移核对 edits/*.edits.json。"
        )
    if old_sha != source_sha256:
        raise ProofreadError(
            f"工作目录 {work_dir} 属于另一本/另一版本的源 EPUB（清单 SHA-256={old_sha[:12]}...，当前={source_sha256[:12]}...）。"
            "请为每本书使用独立工作目录，避免复用错误编辑结果。"
        )

    if existing_edits:
        if old.get("exclude", []) != excludes:
            raise ProofreadError(
                "现有工作目录已含编辑文件且 --exclude 与上次不一致，可能导致章节编号错位；请使用新的独立工作目录。"
            )
        if int(old.get("chunk_chars", 0)) != chunk_chars:
            raise ProofreadError(
                "现有工作目录已含编辑文件且 --chunk-chars 与上次不一致，可能导致分片文件映射改变；请使用新的独立工作目录或保持原 --chunk-chars。"
            )
        if old.get("mode") and old.get("mode") != mode:
            print(
                f"[提示] 工作目录模式从 {old.get('mode')} 切换为 {mode}，已有 {len(existing_edits)} 个编辑文件已原样保留。",
                file=sys.stderr,
            )

    return len(existing_edits)


def cmd_extract(args: argparse.Namespace) -> None:
    if not args.input_epub.exists():
        raise ProofreadError(f"找不到输入文件：{args.input_epub}")
    if args.chunk_chars < 0:
        raise ProofreadError("--chunk-chars 不能为负数")
    if args.max_chapters < 0:
        raise ProofreadError("--max-chapters 不能为负数")

    mode, scan_ads = resolve_extract_mode(args.mode, args.no_clean_ads)
    excludes = parse_exclude_patterns(args.exclude)
    src_epub = args.input_epub.resolve()
    source_sha256 = sha256_file(src_epub)
    source_size = src_epub.stat().st_size

    work_dir: Path = args.work_dir.resolve()
    preserved_edits_count = check_existing_work_dir(
        work_dir=work_dir,
        source_sha256=source_sha256,
        mode=mode,
        excludes=excludes,
        chunk_chars=args.chunk_chars,
    )

    chapters_dir = work_dir / "chapters"
    edits_dir = work_dir / "edits"
    chapters_dir.mkdir(parents=True, exist_ok=True)
    edits_dir.mkdir(parents=True, exist_ok=True)

    manifest_chapters: List[Dict[str, Any]] = []
    extract_log_lines: List[str] = []
    total_chars = 0
    total_rule_edits = 0
    total_ad_candidates = 0
    total_suspects = 0

    with zipfile.ZipFile(src_epub, "r") as zf:
        all_chapters, excluded_by_metadata, excluded_by_pattern = parse_epub_spine(
            zf, exclude_patterns=excludes
        )
        total_spine_chapters = len(all_chapters)
        selected_chapters = all_chapters[: args.max_chapters] if args.max_chapters > 0 else all_chapters
        is_partial_extract = args.max_chapters > 0 and args.max_chapters < total_spine_chapters

        for idx, ch_meta in enumerate(selected_chapters, start=1):
            ch_path = ch_meta["chapter_path"]
            raw_bytes = zf.read(ch_path)
            raw_text, _, detected_enc = decode_xhtml_strict(raw_bytes, ch_path)
            soup = BeautifulSoup(raw_text, "html.parser")
            blocks, nodes = extract_blocks_and_nodes(soup)

            rule_recs = apply_safe_rule_cleanup(ch_path, nodes)
            total_rule_edits += len(rule_recs)
            for rec in rule_recs:
                extract_log_lines.append(json.dumps({"type": "rule_preview", **asdict(rec)}, ensure_ascii=False))

            safe_stem = re.sub(r"[^0-9A-Za-z_\-\u4e00-\u9fff]+", "_", Path(ch_path).stem)
            base_name = f"{idx:03d}_{safe_stem}"
            node_map = {ni.node_id: ni for ni in nodes}

            ad_candidates = scan_ad_candidates(base_name, ch_path, blocks, nodes) if scan_ads else []
            total_ad_candidates += len(ad_candidates)
            for cand in ad_candidates:
                extract_log_lines.append(json.dumps({"type": "ad_candidate", **cand}, ensure_ascii=False))

            suspects = scan_replacement_char_suspects(ch_path, nodes)
            total_suspects += len(suspects)
            for sp in suspects:
                extract_log_lines.append(json.dumps({"type": "suspect", **sp}, ensure_ascii=False))

            block_chunks = split_blocks_into_chunks(blocks, node_map, args.chunk_chars)
            part_total = len(block_chunks)
            chunk_entries: List[Dict[str, Any]] = []
            ch_chars = sum(len(ni.raw_text) for ni in nodes)
            total_chars += ch_chars

            for p_idx, blk_chunk in enumerate(block_chunks, start=1):
                if part_total == 1:
                    text_rel = f"chapters/{base_name}.txt"
                    edits_rel = f"edits/{base_name}.edits.json"
                else:
                    text_rel = f"chapters/{base_name}.part{p_idx:02d}.txt"
                    edits_rel = f"edits/{base_name}.part{p_idx:02d}.edits.json"

                prev_ctx = block_chunks[p_idx - 2][-2:] if p_idx > 1 else []
                next_ctx = block_chunks[p_idx][:2] if p_idx < part_total else []
                chunk_text = render_chunk_text(
                    chapter_path=ch_path,
                    part_idx=p_idx,
                    part_total=part_total,
                    chunk_blocks=blk_chunk,
                    prev_ctx_blocks=prev_ctx,
                    next_ctx_blocks=next_ctx,
                    node_map=node_map,
                    ad_candidates=ad_candidates,
                    suspects=suspects,
                )
                atomic_write_text(work_dir / text_rel, chunk_text)

                part_nids = [nid for blk in blk_chunk for nid in blk.node_ids]
                part_chars = sum(len(node_map[nid].raw_text) for nid in part_nids)
                chunk_entries.append(
                    {
                        "part_index": p_idx,
                        "text_file": text_rel,
                        "edits_file": edits_rel,
                        "node_ids": part_nids,
                        "chars": part_chars,
                    }
                )

            manifest_chapters.append(
                {
                    "index": idx,
                    "chapter_path": ch_path,
                    "base_name": base_name,
                    "idref": ch_meta["idref"],
                    "linear": ch_meta["linear"],
                    "encoding": detected_enc,
                    "chapter_sha256": sha256_bytes(raw_bytes),
                    "text_file": chunk_entries[0]["text_file"],
                    "edits_file": chunk_entries[0]["edits_file"],
                    "paragraphs": len(blocks),
                    "nodes": len(nodes),
                    "chars": ch_chars,
                    "rule_edits": len(rule_recs),
                    "ad_candidates": ad_candidates,
                    "suspects": suspects,
                    "chunks": chunk_entries,
                }
            )

    manifest = {
        "manifest_version": MANIFEST_VERSION,
        "source_epub": str(src_epub),
        "source_sha256": source_sha256,
        "source_size": source_size,
        "mode": mode,
        "clean_ads": scan_ads,
        "exclude": excludes,
        "chunk_chars": args.chunk_chars,
        "is_partial_extract": is_partial_extract,
        "max_chapters": args.max_chapters,
        "total_spine_chapters": total_spine_chapters,
        "excluded_by_metadata": excluded_by_metadata,
        "excluded_by_pattern": excluded_by_pattern,
        "total_chapters": len(manifest_chapters),
        "total_chars": total_chars,
        "total_rule_edits": total_rule_edits,
        "total_ad_candidates": total_ad_candidates,
        "total_suspects": total_suspects,
        "chapters": manifest_chapters,
    }
    atomic_write_text(work_dir / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    summary = {
        "type": "extract_summary",
        "mode": mode,
        "is_partial_extract": is_partial_extract,
        "total_spine_chapters": total_spine_chapters,
        "extracted_chapters": len(manifest_chapters),
        "total_chars": total_chars,
        "rule_edits_preview": total_rule_edits,
        "ad_candidates": total_ad_candidates,
        "suspects": total_suspects,
        "preserved_edits_files": preserved_edits_count,
    }
    extract_log_lines.append(json.dumps(summary, ensure_ascii=False))
    atomic_write_text(work_dir / "extract.log.jsonl", "\n".join(extract_log_lines) + "\n")

    partial_tag = (
        f" [部分处理：仅前 {len(manifest_chapters)} / 共 {total_spine_chapters} 章]"
        if is_partial_extract
        else ""
    )
    print(f"解包完成{partial_tag}：模式={mode}，正文 {len(manifest_chapters)} 章，共 {total_chars:,} 字")
    print(
        f"预扫描：规则可清隐形字符 {total_rule_edits} 处，广告待确认候选 {total_ad_candidates} 条（未自动删除），缺字疑点  {total_suspects} 处"
    )
    if excluded_by_metadata:
        print(f"元数据自动跳过目录页：{len(excluded_by_metadata)} 个")
    if excluded_by_pattern:
        print(f"--exclude 跳过：{len(excluded_by_pattern)} 个")
    if preserved_edits_count:
        print(f"续跑保留已有编辑文件：{preserved_edits_count} 个")
    print(f"工作目录：{work_dir}")
    print(f"清单文件：{work_dir / 'manifest.json'}")
    print(f"预检日志：{work_dir / 'extract.log.jsonl'}")


def load_and_check_manifest(work_dir: Path) -> Tuple[Dict[str, Any], Path]:
    manifest_path = work_dir / "manifest.json"
    if not manifest_path.exists():
        raise ProofreadError(f"找不到工作目录清单：{manifest_path}")

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ProofreadError(f"manifest.json JSON 无效：{manifest_path} ({exc})") from exc

    if not isinstance(manifest, dict) or not isinstance(manifest.get("chapters"), list):
        raise ProofreadError(f"manifest.json 结构无效：{manifest_path}")

    src_epub_str = manifest.get("source_epub")
    if not isinstance(src_epub_str, str) or not src_epub_str:
        raise ProofreadError("manifest.json 缺少有效的 source_epub")
    src_epub = Path(src_epub_str)
    if not src_epub.exists():
        raise ProofreadError(f"找不到原始 EPUB：{src_epub}")

    # 旧清单兼容判断：缺少 source_sha256 时无法确认源书与节点映射一致，拒绝回写并保留已有 edits 文件
    if not manifest.get("source_sha256") or manifest.get("manifest_version", 1) < MANIFEST_VERSION:
        raise ProofreadError(
            f"检测到旧版 manifest.json（version={manifest.get('manifest_version', 1)}，缺少 source_sha256 或新版节点/候选元数据）。\n"
            "旧版与新版在广告默认保留、U+FFFD 保留及语义控制字符策略上存在差异，无法可靠自动回写。\n"
            f"已有编辑文件（{work_dir / 'edits'}）已完整保留，请使用新的独立工作目录重新运行 extract 并迁移核对编辑文件。"
        )

    actual_sha = sha256_file(src_epub)
    if actual_sha != manifest["source_sha256"]:
        raise ProofreadError(
            f"源 EPUB 在提取后发生变化，已停止回写：{src_epub}\n"
            f"  清单 SHA-256：{manifest['source_sha256']}\n"
            f"  当前 SHA-256：{actual_sha}\n"
            "请确认源文件版本，或使用新的独立工作目录重新 extract。"
        )

    if "mode" not in manifest:
        manifest["mode"] = "both" if manifest.get("clean_ads", True) else "proofread"
        print(f"[提示] 清单缺少 mode 字段，按兼容默认设为 {manifest['mode']}。", file=sys.stderr)

    return manifest, src_epub


def resolve_apply_mode(manifest_mode: str, override_mode: Optional[str]) -> str:
    if not override_mode:
        return manifest_mode
    if manifest_mode == "proofread" and override_mode == "ads-only":
        raise ProofreadError("提取时为 proofread 模式（未扫描广告候选），无法以 apply --mode ads-only 执行；请使用 --mode ads-only 重新 extract。")
    return override_mode


def run_apply_pipeline(
    work_dir: Path,
    manifest: Dict[str, Any],
    src_epub: Path,
    mode: str,
    allow_partial: bool,
) -> Tuple[Dict[str, bytes], List[str], Dict[str, Any], bool]:
    """
    dry-run 与正式 apply 共用的唯一校验与回写流水线。
    返回 (modified_files, log_lines, stats, has_error)。
    """
    modified_files: Dict[str, bytes] = {}
    log_lines: List[str] = []
    stats: Dict[str, Any] = {
        "mode": mode,
        "is_partial_extract": bool(manifest.get("is_partial_extract", False)),
        "max_chapters": int(manifest.get("max_chapters", 0)),
        "total_spine_chapters": int(manifest.get("total_spine_chapters", len(manifest["chapters"]))),
        "extracted_chapters": len(manifest["chapters"]),
        "is_partial_apply": False,
        "checked_chapters": 0,
        "no_change_chapters": 0,
        "pending_chapters": 0,
        "missing_required_chapters": 0,
        "rule_edits": 0,
        "model_edits": 0,
        "approved_ad_edits": 0,
        "ad_candidates_pending": 0,
        "suspects": 0,
        "rejected_edits": 0,
        "invalid_json_files": 0,
        "xhtml_validation_errors": 0,
    }
    has_error = False
    is_partial_apply = False

    with zipfile.ZipFile(src_epub, "r") as zf:
        zip_names = set(zf.namelist())
        for ch_info in manifest["chapters"]:
            ch_path = ch_info["chapter_path"]
            if ch_path not in zip_names:
                raise ProofreadError(f"源 EPUB 缺少清单中的章节：{ch_path}")

            raw_bytes = zf.read(ch_path)
            expected_ch_sha = ch_info.get("chapter_sha256")
            if expected_ch_sha and sha256_bytes(raw_bytes) != expected_ch_sha:
                raise ProofreadError(f"章节内容哈希不匹配：{ch_path}")

            chunks = ch_info.get("chunks") or [
                {
                    "part_index": 1,
                    "edits_file": ch_info["edits_file"],
                    "node_ids": None,
                }
            ]
            ad_candidates = ch_info.get("ad_candidates", []) if mode != "proofread" else []
            extract_suspects = ch_info.get("suspects", [])

            submitted_items: List[Tuple[str, Optional[Set[int]], int, Any]] = []
            chapter_suspects: List[Dict[str, Any]] = list(extract_suspects)
            present_chunks = 0
            missing_chunks: List[str] = []
            chapter_json_invalid = False

            for chk in chunks:
                rel_edits = chk["edits_file"]
                edits_path = work_dir / rel_edits
                if not edits_path.exists():
                    missing_chunks.append(rel_edits)
                    continue

                present_chunks += 1
                try:
                    payload = json.loads(edits_path.read_text(encoding="utf-8"))
                except json.JSONDecodeError as exc:
                    chapter_json_invalid = True
                    stats["invalid_json_files"] += 1
                    stats["rejected_edits"] += 1
                    has_error = True
                    msg = f"JSON 格式无效：{rel_edits} ({exc})"
                    log_lines.append(
                        json.dumps(
                            {"type": "error", "chapter": ch_path, "edits_file": rel_edits, "why": msg},
                            ensure_ascii=False,
                        )
                    )
                    continue

                if not isinstance(payload, dict) or not isinstance(payload.get("edits"), list):
                    chapter_json_invalid = True
                    stats["invalid_json_files"] += 1
                    stats["rejected_edits"] += 1
                    has_error = True
                    msg = f"JSON 结构无效（须为 {{\"edits\": [...]}}）：{rel_edits}"
                    log_lines.append(
                        json.dumps(
                            {"type": "error", "chapter": ch_path, "edits_file": rel_edits, "why": msg},
                            ensure_ascii=False,
                        )
                    )
                    continue

                if "suspects" in payload:
                    if not isinstance(payload["suspects"], list):
                        chapter_json_invalid = True
                        stats["invalid_json_files"] += 1
                        stats["rejected_edits"] += 1
                        has_error = True
                        msg = f"suspects 字段须为数组：{rel_edits}"
                        log_lines.append(
                            json.dumps(
                                {"type": "error", "chapter": ch_path, "edits_file": rel_edits, "why": msg},
                                ensure_ascii=False,
                            )
                        )
                        continue
                    for sp in payload["suspects"]:
                        chapter_suspects.append({"chapter": ch_path, "edits_file": rel_edits, "source": "agent", "detail": sp})

                raw_nids = chk.get("node_ids")
                allowed_nids = set(raw_nids) if isinstance(raw_nids, list) else None
                for e_idx, edit in enumerate(payload["edits"]):
                    submitted_items.append((rel_edits, allowed_nids, e_idx, edit))

            # 记录本章疑点
            for sp in chapter_suspects:
                stats["suspects"] += 1
                log_lines.append(json.dumps({"type": "suspect", **sp}, ensure_ascii=False))

            # 判断缺章/缺分片状态
            if missing_chunks:
                if mode == "ads-only" and present_chunks == 0:
                    # 只去广告模式无需提交正文校对 JSON：保留原章节内容与未批准候选
                    stats["pending_chapters"] += 1
                    stats["ad_candidates_pending"] += len(ad_candidates)
                    for cand in ad_candidates:
                        log_lines.append(json.dumps({"type": "ad_candidate", **cand, "status": "pending_kept"}, ensure_ascii=False))
                    log_lines.append(
                        json.dumps(
                            {"type": "chapter_status", "chapter": ch_path, "status": "kept_original_ads_only", "missing_files": missing_chunks},
                            ensure_ascii=False,
                        )
                    )
                    continue
                if allow_partial and present_chunks == 0:
                    # --allow-partial 跳过的未提交章节必须保持原始内容
                    is_partial_apply = True
                    stats["pending_chapters"] += 1
                    stats["ad_candidates_pending"] += len(ad_candidates)
                    for cand in ad_candidates:
                        log_lines.append(json.dumps({"type": "ad_candidate", **cand, "status": "pending_kept"}, ensure_ascii=False))
                    log_lines.append(
                        json.dumps(
                            {"type": "chapter_status", "chapter": ch_path, "status": "skipped_partial", "missing_files": missing_chunks},
                            ensure_ascii=False,
                        )
                    )
                    continue
                if not allow_partial:
                    has_error = True
                    stats["missing_required_chapters"] += 1
                    stats["pending_chapters"] += 1
                    log_lines.append(
                        json.dumps(
                            {
                                "type": "error",
                                "chapter": ch_path,
                                "missing_files": missing_chunks,
                                "why": f"缺少校对 JSON（无修改章节须提交 {{\"edits\": []}}）：{', '.join(missing_chunks)}",
                            },
                            ensure_ascii=False,
                        )
                    )
                    # 若已有部分分片提交，仍继续校验它们以便一次性暴露所有错误
                    if present_chunks == 0:
                        continue
                else:
                    # allow_partial 且仅提交了长章的部分分片：仍校验已提交分片，本章暂标记部分待补
                    is_partial_apply = True
                    stats["pending_chapters"] += 1

            if chapter_json_invalid:
                continue

            raw_text, xml_decl, _ = decode_xhtml_strict(raw_bytes, ch_path)
            orig_soup = BeautifulSoup(raw_text, "html.parser")
            soup = BeautifulSoup(raw_text, "html.parser")
            _, nodes = extract_blocks_and_nodes(soup)

            # 1. 安全规则清洗（仅 U+200B / U+FEFF，不含 U+FFFD 与语义控制字符）
            rule_recs = apply_safe_rule_cleanup(ch_path, nodes)
            snapshots = {ni.node_id: ni.raw_text for ni in nodes}

            # 2. 基于单份原始节点快照预定位并校验全部提交编辑
            planned, rejected = validate_and_plan_chapter_edits(
                chapter_path=ch_path,
                snapshots=snapshots,
                submitted_items=submitted_items,
                ad_candidates=ad_candidates,
                mode=mode,
            )

            if rejected:
                has_error = True
                stats["rejected_edits"] += len(rejected)
                for rj in rejected:
                    log_lines.append(json.dumps({"type": "rejected", **rj}, ensure_ascii=False))

            # 若章节有缺失必填分片且不是 allow_partial，则仅记录校验结果，不标记为已检查完成
            if missing_chunks and not allow_partial:
                continue

            applied_recs = apply_planned_edits_to_nodes(nodes, planned) if (planned and not rejected) else []
            approved_cids = {r.candidate_id for r in applied_recs if r.source == "ad" and r.candidate_id}

            for cand in ad_candidates:
                if cand["candidate_id"] not in approved_cids:
                    stats["ad_candidates_pending"] += 1
                    log_lines.append(json.dumps({"type": "ad_candidate", **cand, "status": "pending_kept"}, ensure_ascii=False))

            model_cnt = sum(1 for r in applied_recs if r.source == "agent")
            ad_cnt = sum(1 for r in applied_recs if r.source == "ad")
            rule_cnt = len(rule_recs)

            if not missing_chunks:
                stats["checked_chapters"] += 1
                if rule_cnt == 0 and model_cnt == 0 and ad_cnt == 0:
                    stats["no_change_chapters"] += 1

            stats["rule_edits"] += rule_cnt
            stats["model_edits"] += model_cnt
            stats["approved_ad_edits"] += ad_cnt

            for rec in rule_recs + applied_recs:
                log_lines.append(json.dumps({"type": "edit", **asdict(rec)}, ensure_ascii=False))

            if (rule_recs or applied_recs) and not rejected:
                update_meta_charset_in_soup(soup)
                output_html = normalize_utf8_declarations(soup, str(soup), xml_decl)
                new_bytes = output_html.encode("utf-8")
                verr = validate_modified_xhtml(ch_path, raw_text, orig_soup, new_bytes)
                if verr:
                    has_error = True
                    stats["xhtml_validation_errors"] += 1
                    stats["rejected_edits"] += 1
                    log_lines.append(
                        json.dumps({"type": "error", "chapter": ch_path, "why": verr}, ensure_ascii=False)
                    )
                else:
                    modified_files[ch_path] = new_bytes

            ch_status = (
                "partial_parts"
                if missing_chunks
                else ("rejected" if rejected else ("no_change" if (rule_cnt + model_cnt + ad_cnt == 0) else "modified"))
            )
            log_lines.append(
                json.dumps(
                    {
                        "type": "chapter_status",
                        "chapter": ch_path,
                        "status": ch_status,
                        "rule_edits": rule_cnt,
                        "model_edits": model_cnt,
                        "approved_ad_edits": ad_cnt,
                        "rejected_edits": len(rejected),
                    },
                    ensure_ascii=False,
                )
            )

    stats["is_partial_apply"] = is_partial_apply
    stats["has_error"] = has_error
    log_lines.append(json.dumps({"type": "summary", **stats}, ensure_ascii=False))
    return modified_files, log_lines, stats, has_error


def cmd_apply(args: argparse.Namespace) -> None:
    work_dir: Path = args.work_dir.resolve()
    manifest, src_epub = load_and_check_manifest(work_dir)
    mode = resolve_apply_mode(manifest["mode"], args.mode)

    output_epub = (
        args.output.resolve()
        if args.output
        else src_epub.with_name(f"{src_epub.stem}_proofread.epub")
    )
    if not args.dry_run and output_epub == src_epub.resolve():
        raise ProofreadError(f"禁止覆写原始 EPUB 文件：{src_epub}")

    log_path = (
        output_epub.with_suffix(".dryrun.jsonl")
        if args.dry_run
        else output_epub.with_suffix(".log.jsonl")
    )

    modified_files, log_lines, stats, has_error = run_apply_pipeline(
        work_dir=work_dir,
        manifest=manifest,
        src_epub=src_epub,
        mode=mode,
        allow_partial=args.allow_partial,
    )

    atomic_write_text(log_path, "\n".join(log_lines) + "\n")

    partial_notes: List[str] = []
    if stats["is_partial_extract"]:
        partial_notes.append(
            f"部分处理（--max-chapters={stats['max_chapters']}，仅涵盖前 {stats['extracted_chapters']} / 共 {stats['total_spine_chapters']} 章）"
        )
    if stats["is_partial_apply"]:
        partial_notes.append("部分应用（--allow-partial 跳过了未提交章节并保留原始内容）")

    if has_error:
        print(
            f"[校验失败] {'预检' if args.dry_run else '正式打包'}已中止，未生成输出 EPUB。",
            file=sys.stderr,
        )
    elif args.dry_run:
        print("[Dry-Run 预检通过] 未生成输出 EPUB。")
    else:
        write_and_verify_epub_atomic(src_epub, output_epub, modified_files)
        print(f"已生成并通过校验的新 EPUB：{output_epub}")

    if partial_notes:
        print("范围标注：" + "；".join(partial_notes))
    print(f"日志路径：{log_path}")
    print(
        "统计："
        f"模式={stats['mode']} | "
        f"已检查={stats['checked_chapters']} | "
        f"无修改={stats['no_change_chapters']} | "
        f"待处理={stats['pending_chapters']} | "
        f"规则修改={stats['rule_edits']} | "
        f"模型修改={stats['model_edits']} | "
        f"批准删广告={stats['approved_ad_edits']} | "
        f"广告候选保留={stats['ad_candidates_pending']} | "
        f"疑点={stats['suspects']} | "
        f"拦截/错误={stats['rejected_edits']}"
    )

    if has_error:
        # 打印前 20 条拦截/错误原因
        shown = 0
        for line in log_lines:
            obj = json.loads(line)
            if obj.get("type") in ("rejected", "error"):
                print(f"  - [{obj['type']}] {obj.get('chapter', '')}: {obj.get('why', '')}", file=sys.stderr)
                shown += 1
                if shown >= 20:
                    break
        raise ValidationFailedError("校验未通过")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="EPUB 中文小说清洗与原生 Agent 校对工具（extract + apply，免 API Key）"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_ext = sub.add_parser(
        "extract",
        help="解包 EPUB 正文并输出带稳定节点编号的纯文本（默认仅生成广告候选，不自动删除）",
    )
    p_ext.add_argument("input_epub", type=Path, help="输入的本地 EPUB 文件路径")
    p_ext.add_argument("-w", "--work-dir", type=Path, required=True, help="每本书独立的工作目录（如 /tmp/epub_work_book1）")
    p_ext.add_argument(
        "--mode",
        choices=VALID_MODES,
        default="both",
        help="工作模式：both（默认，纠错+生成广告待确认候选，不自动删除）、proofread（只纠错，关闭广告处理）、ads-only（只去广告，apply 无需提交正文校对 JSON）",
    )
    p_ext.add_argument(
        "--exclude",
        default="",
        help="逗号分隔的跳过文件名/路径关键词（如 cover,titlepage,notes）；目录页已优先按 EPUB 元数据自动识别跳过",
    )
    p_ext.add_argument(
        "--max-chapters",
        type=int,
        default=0,
        help="仅解包前 N 章用于试跑（0 表示全部；>0 时 manifest 与 apply 结果明确标注为部分处理）",
    )
    p_ext.add_argument(
        "--chunk-chars",
        type=int,
        default=DEFAULT_CHUNK_CHARS,
        help=f"长章按段落切分的字符预算（默认 {DEFAULT_CHUNK_CHARS}；0 表示不切分），切片附相邻段落只读上下文",
    )
    p_ext.add_argument(
        "--no-clean-ads",
        action="store_true",
        help="旧参数兼容（已弃用）：等价于 --mode proofread（关闭广告处理；与 --mode ads-only 冲突）",
    )
    p_ext.set_defaults(func=cmd_extract)

    p_app = sub.add_parser(
        "apply",
        help="严格校验 edits/*.edits.json 并原子回写重打包为新 EPUB（与 --dry-run 共用同一套校验）",
    )
    p_app.add_argument("work_dir", type=Path, help="extract 生成的工作目录")
    p_app.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="输出 EPUB 路径（默认：<原文件名>_proofread.epub，绝不覆写原书）",
    )
    p_app.add_argument(
        "--mode",
        choices=VALID_MODES,
        default=None,
        help="可选覆盖校验模式（默认沿用 manifest.json 中的 mode；proofread 提取的目录不可切到 ads-only）",
    )
    p_app.add_argument(
        "--allow-partial",
        action="store_true",
        help="仅允许跳过尚未提交校对结果的章节（保持原始内容），仍严格拦截无效 JSON、定位失败、冲突及源变更",
    )
    p_app.add_argument(
        "--dry-run",
        action="store_true",
        help="预检模式：与正式 apply 共用完全相同的校验，仅生成 .dryrun.jsonl，不生成输出 EPUB",
    )
    p_app.set_defaults(func=cmd_apply)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        args.func(args)
    except ValidationFailedError:
        sys.exit(2)
    except ProofreadError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
