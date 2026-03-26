"""
报告文档构建与导出服务。

核心能力：
- 结构化 ReportDocument / ReportSection
- 导出 Markdown / HTML
- 导出 PDF（若缺少 PDF 依赖则优雅回退到 HTML）
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _slugify_filename(value: str) -> str:
    text = re.sub(r"\s+", "_", str(value or "").strip())
    text = re.sub(r"[^0-9A-Za-z_\-\u4e00-\u9fff]+", "", text)
    return text[:80] or "report"


def _stringify_scalar(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _looks_like_mapping_table(content: Any) -> bool:
    return (
        isinstance(content, list)
        and bool(content)
        and all(isinstance(item, dict) for item in content)
    )


@dataclass
class ReportSection:
    title: str
    content: Any = ""
    level: int = 2
    kind: str = "markdown"
    metadata: Dict[str, Any] = field(default_factory=dict)
    children: List["ReportSection"] = field(default_factory=list)


@dataclass
class ReportDocument:
    title: str
    subtitle: Optional[str] = None
    summary: Optional[str] = None
    sections: List[ReportSection] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    generated_at: str = field(default_factory=_utc_now_iso)


class SimpleMarkdownRenderer:
    """轻量 Markdown -> HTML 渲染器，避免强依赖第三方 markdown 包。"""

    _BOLD_PATTERN = re.compile(r"\*\*(.+?)\*\*")
    _ITALIC_PATTERN = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)")
    _INLINE_CODE_PATTERN = re.compile(r"`([^`]+)`")
    _LINK_PATTERN = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")

    @classmethod
    def inline(cls, text: str) -> str:
        escaped = html.escape(text or "")
        escaped = cls._LINK_PATTERN.sub(
            lambda match: (
                f'<a href="{html.escape(match.group(2), quote=True)}" target="_blank" rel="noreferrer">'
                f"{html.escape(match.group(1))}</a>"
            ),
            escaped,
        )
        escaped = cls._INLINE_CODE_PATTERN.sub(
            lambda match: f"<code>{html.escape(match.group(1))}</code>",
            escaped,
        )
        escaped = cls._BOLD_PATTERN.sub(r"<strong>\1</strong>", escaped)
        escaped = cls._ITALIC_PATTERN.sub(r"<em>\1</em>", escaped)
        return escaped

    @classmethod
    def to_html(cls, markdown_text: str) -> str:
        lines = str(markdown_text or "").splitlines()
        blocks: List[str] = []
        paragraph: List[str] = []
        list_items: List[str] = []
        ordered_list_items: List[str] = []
        in_code_block = False
        code_lines: List[str] = []

        def flush_paragraph() -> None:
            nonlocal paragraph
            if paragraph:
                blocks.append(f"<p>{cls.inline(' '.join(paragraph).strip())}</p>")
            paragraph = []

        def flush_unordered_list() -> None:
            nonlocal list_items
            if list_items:
                items = "".join(f"<li>{cls.inline(item)}</li>" for item in list_items)
                blocks.append(f"<ul>{items}</ul>")
            list_items = []

        def flush_ordered_list() -> None:
            nonlocal ordered_list_items
            if ordered_list_items:
                items = "".join(f"<li>{cls.inline(item)}</li>" for item in ordered_list_items)
                blocks.append(f"<ol>{items}</ol>")
            ordered_list_items = []

        def flush_code_block() -> None:
            nonlocal code_lines
            if code_lines:
                blocks.append(f"<pre><code>{html.escape(chr(10).join(code_lines))}</code></pre>")
            code_lines = []

        for raw_line in lines:
            line = raw_line.rstrip()
            stripped = line.strip()

            if stripped.startswith("```"):
                flush_paragraph()
                flush_unordered_list()
                flush_ordered_list()
                if in_code_block:
                    flush_code_block()
                    in_code_block = False
                else:
                    in_code_block = True
                continue

            if in_code_block:
                code_lines.append(line)
                continue

            if not stripped:
                flush_paragraph()
                flush_unordered_list()
                flush_ordered_list()
                continue

            heading_match = re.match(r"^(#{1,6})\s+(.+)$", stripped)
            if heading_match:
                flush_paragraph()
                flush_unordered_list()
                flush_ordered_list()
                level = len(heading_match.group(1))
                blocks.append(f"<h{level}>{cls.inline(heading_match.group(2).strip())}</h{level}>")
                continue

            if stripped in {"---", "***"}:
                flush_paragraph()
                flush_unordered_list()
                flush_ordered_list()
                blocks.append("<hr />")
                continue

            if stripped.startswith(">"):
                flush_paragraph()
                flush_unordered_list()
                flush_ordered_list()
                blocks.append(f"<blockquote>{cls.inline(stripped[1:].strip())}</blockquote>")
                continue

            unordered_match = re.match(r"^[-*]\s+(.+)$", stripped)
            if unordered_match:
                flush_paragraph()
                flush_ordered_list()
                list_items.append(unordered_match.group(1).strip())
                continue

            ordered_match = re.match(r"^\d+\.\s+(.+)$", stripped)
            if ordered_match:
                flush_paragraph()
                flush_unordered_list()
                ordered_list_items.append(ordered_match.group(1).strip())
                continue

            paragraph.append(stripped)

        flush_paragraph()
        flush_unordered_list()
        flush_ordered_list()
        if in_code_block:
            flush_code_block()

        return "\n".join(blocks)


class ReportBuilder:
    def build(self, session_id: str, messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        assistant_messages = [message for message in messages if message.get("role") == "assistant"]
        title = f"OpsMind 会话报告 {session_id}"
        summary = str(assistant_messages[0].get("content") or "").strip() if assistant_messages else ""
        sections = []
        for index, message in enumerate(assistant_messages, start=1):
            metadata = message.get("metadata") or {}
            sections.append(
                {
                    "heading": f"分析结果 {index}",
                    "content": str(message.get("content") or "").strip(),
                    "charts": [
                        str(item.get("url") or item.get("filename"))
                        for item in metadata.get("charts", []) or []
                        if isinstance(item, dict)
                    ],
                    "tables": [],
                }
            )
        return {
            "title": title,
            "generated_at": _utc_now_iso(),
            "session_id": session_id,
            "user_display_name": "OpsMind 用户",
            "summary": summary,
            "sections": sections,
            "data_sources": [],
        }

    def build_document(self, payload: Dict[str, Any]) -> ReportDocument:
        if not isinstance(payload, dict):
            raise ValueError("报告载荷必须是 JSON 对象")

        title = str(payload.get("title") or "").strip()
        if not title:
            raise ValueError("报告 title 不能为空")

        sections_payload = payload.get("sections") or []
        if not isinstance(sections_payload, list):
            raise ValueError("报告 sections 必须是数组")

        return ReportDocument(
            title=title,
            subtitle=_string_or_none(payload.get("subtitle")),
            summary=_string_or_none(payload.get("summary")),
            metadata=dict(payload.get("metadata") or {}),
            generated_at=_string_or_none(payload.get("generated_at")) or _utc_now_iso(),
            sections=[self._build_section(section, default_level=2) for section in sections_payload],
        )

    def export(self, payload: Dict[str, Any], export_format: str) -> Dict[str, Any]:
        document = self.build_document(payload)
        requested_format = self._normalize_format(export_format)

        if requested_format == "markdown":
            content = self.render_markdown(document).encode("utf-8")
            actual_format = "markdown"
            media_type = "text/markdown; charset=utf-8"
            warning = None
        elif requested_format == "html":
            content = self.render_html(document).encode("utf-8")
            actual_format = "html"
            media_type = "text/html; charset=utf-8"
            warning = None
        else:
            pdf_result = self.render_pdf(document)
            content = pdf_result["content"]
            actual_format = pdf_result["actual_format"]
            media_type = pdf_result["media_type"]
            warning = pdf_result.get("warning")

        filename = f"{_slugify_filename(document.title)}.{self._extension_for(actual_format)}"
        return {
            "requested_format": requested_format,
            "actual_format": actual_format,
            "media_type": media_type,
            "filename": filename,
            "content": content,
            "warning": warning,
            "document": document,
        }

    def render_markdown(self, document: ReportDocument) -> str:
        blocks: List[str] = [f"# {document.title}"]

        if document.subtitle:
            blocks.append(document.subtitle)

        if document.metadata:
            blocks.append("## Metadata")
            blocks.extend(
                f"- **{key}**: {self._render_inline_markdown(value)}"
                for key, value in document.metadata.items()
            )

        blocks.append(f"- **Generated At**: {document.generated_at}")

        if document.summary:
            blocks.append("## Summary")
            blocks.append(document.summary)

        for section in document.sections:
            blocks.extend(self._render_section_markdown(section))

        return "\n\n".join(block for block in blocks if str(block).strip()).strip() + "\n"

    def to_markdown(self, doc: Any) -> str:
        document = doc if isinstance(doc, ReportDocument) else self.build_document(doc)
        return self.render_markdown(document)

    def render_html(self, document: ReportDocument) -> str:
        metadata_html = ""
        if document.metadata:
            items = "".join(
                f"<li><strong>{html.escape(str(key))}</strong><span>{html.escape(_stringify_scalar(value))}</span></li>"
                for key, value in document.metadata.items()
            )
            metadata_html = f"<section class=\"meta\"><h2>Metadata</h2><ul>{items}</ul></section>"

        summary_html = ""
        if document.summary:
            summary_html = (
                "<section class=\"summary\">"
                "<h2>Summary</h2>"
                f"{self._render_content_html(document.summary, kind='markdown')}"
                "</section>"
            )

        sections_html = "".join(self._render_section_html(section) for section in document.sections)
        subtitle_html = f"<p class=\"subtitle\">{html.escape(document.subtitle)}</p>" if document.subtitle else ""

        return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{html.escape(document.title)}</title>
  <style>
    :root {{
      color-scheme: light;
      --bg: #f6f3ee;
      --paper: #fffdf8;
      --ink: #1f1b16;
      --muted: #5f574e;
      --line: #ddd2c2;
      --accent: #8d5b2d;
      --accent-soft: #efe2d2;
      --code: #2b251f;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 32px 20px 48px;
      background:
        radial-gradient(circle at top left, rgba(141, 91, 45, 0.12), transparent 34%),
        linear-gradient(180deg, #f7f0e6 0%, var(--bg) 100%);
      color: var(--ink);
      font-family: "Georgia", "Songti SC", "Noto Serif CJK SC", serif;
      line-height: 1.7;
    }}
    main {{
      max-width: 900px;
      margin: 0 auto;
      padding: 40px;
      background: var(--paper);
      border: 1px solid var(--line);
      box-shadow: 0 18px 50px rgba(69, 42, 15, 0.08);
    }}
    h1, h2, h3, h4, h5, h6 {{
      color: var(--ink);
      line-height: 1.25;
      margin: 1.4em 0 0.6em;
    }}
    h1 {{
      font-size: 2.4rem;
      margin-top: 0;
      letter-spacing: 0.02em;
    }}
    .subtitle {{
      color: var(--muted);
      font-size: 1.1rem;
      margin-top: -0.4rem;
    }}
    .meta {{
      margin: 1.8rem 0;
      padding: 1rem 1.2rem;
      background: var(--accent-soft);
      border-left: 4px solid var(--accent);
    }}
    .meta ul {{
      list-style: none;
      padding: 0;
      margin: 0;
      display: grid;
      gap: 0.5rem;
    }}
    .meta li {{
      display: grid;
      grid-template-columns: minmax(120px, 180px) 1fr;
      gap: 0.75rem;
    }}
    p, ul, ol, blockquote, pre, table {{
      margin: 0 0 1rem;
    }}
    blockquote {{
      margin-left: 0;
      padding: 0.75rem 1rem;
      border-left: 4px solid var(--accent);
      background: rgba(141, 91, 45, 0.08);
      color: var(--muted);
    }}
    code {{
      font-family: "SFMono-Regular", "Menlo", monospace;
      background: rgba(43, 37, 31, 0.08);
      color: var(--code);
      padding: 0.1rem 0.35rem;
      border-radius: 4px;
    }}
    pre {{
      padding: 1rem;
      overflow-x: auto;
      background: #2b251f;
      color: #f7efe4;
      border-radius: 10px;
    }}
    pre code {{
      background: transparent;
      color: inherit;
      padding: 0;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.95rem;
    }}
    th, td {{
      border: 1px solid var(--line);
      padding: 0.65rem 0.75rem;
      text-align: left;
      vertical-align: top;
    }}
    th {{
      background: #f4ebdf;
    }}
    hr {{
      border: 0;
      border-top: 1px solid var(--line);
      margin: 2rem 0;
    }}
    .generated-at {{
      color: var(--muted);
      font-size: 0.95rem;
      margin-top: 1rem;
    }}
    @media print {{
      body {{
        padding: 0;
        background: white;
      }}
      main {{
        box-shadow: none;
        border: none;
        max-width: none;
        padding: 0;
      }}
    }}
  </style>
</head>
<body>
  <main>
    <header>
      <h1>{html.escape(document.title)}</h1>
      {subtitle_html}
      <p class="generated-at">Generated At: {html.escape(document.generated_at)}</p>
    </header>
    {metadata_html}
    {summary_html}
    {sections_html}
  </main>
</body>
</html>
"""

    def to_html(self, doc: Any) -> str:
        document = doc if isinstance(doc, ReportDocument) else self.build_document(doc)
        return self.render_html(document)

    def render_pdf(self, document: ReportDocument) -> Dict[str, Any]:
        html_content = self.render_html(document)
        try:
            from weasyprint import HTML

            pdf_bytes = HTML(string=html_content).write_pdf()
            return {
                "content": pdf_bytes,
                "actual_format": "pdf",
                "media_type": "application/pdf",
                "warning": None,
            }
        except Exception as exc:
            warning = (
                "PDF 导出依赖不可用，已自动回退为 HTML。"
                f" 详细原因: {type(exc).__name__}: {exc}"
            )
            return {
                "content": html_content.encode("utf-8"),
                "actual_format": "html",
                "media_type": "text/html; charset=utf-8",
                "warning": warning,
            }

    def to_pdf_bytes(self, doc: Any) -> bytes:
        document = doc if isinstance(doc, ReportDocument) else self.build_document(doc)
        return self.render_pdf(document)["content"]

    def _build_section(self, payload: Dict[str, Any], default_level: int) -> ReportSection:
        if isinstance(payload, str):
            return ReportSection(title="Section", content=payload, level=default_level)
        if not isinstance(payload, dict):
            raise ValueError("section 必须是对象或字符串")

        title = str(payload.get("title") or "").strip() or "Section"
        level = int(payload.get("level") or default_level)
        children_payload = payload.get("children") or []
        if not isinstance(children_payload, list):
            raise ValueError("section.children 必须是数组")

        return ReportSection(
            title=title,
            content=payload.get("content", ""),
            level=max(2, min(level, 6)),
            kind=str(payload.get("kind") or "markdown").strip().lower() or "markdown",
            metadata=dict(payload.get("metadata") or {}),
            children=[self._build_section(child, default_level=min(level + 1, 6)) for child in children_payload],
        )

    def _render_section_markdown(self, section: ReportSection) -> List[str]:
        heading = f"{'#' * max(2, min(section.level, 6))} {section.title}"
        blocks = [heading]
        if section.metadata:
            blocks.extend(
                f"- **{key}**: {self._render_inline_markdown(value)}"
                for key, value in section.metadata.items()
            )
        rendered_content = self._render_content_markdown(section.content)
        if rendered_content:
            blocks.append(rendered_content)
        for child in section.children:
            blocks.extend(self._render_section_markdown(child))
        return blocks

    def _render_section_html(self, section: ReportSection) -> str:
        heading_level = max(2, min(section.level, 6))
        metadata_html = ""
        if section.metadata:
            items = "".join(
                f"<li><strong>{html.escape(str(key))}</strong>: {html.escape(_stringify_scalar(value))}</li>"
                for key, value in section.metadata.items()
            )
            metadata_html = f"<ul>{items}</ul>"
        content_html = self._render_content_html(section.content, kind=section.kind)
        children_html = "".join(self._render_section_html(child) for child in section.children)
        return (
            "<section>"
            f"<h{heading_level}>{html.escape(section.title)}</h{heading_level}>"
            f"{metadata_html}"
            f"{content_html}"
            f"{children_html}"
            "</section>"
        )

    def _render_content_markdown(self, content: Any) -> str:
        if content is None:
            return ""
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, dict):
            lines = [f"- **{key}**: {self._render_inline_markdown(value)}" for key, value in content.items()]
            return "\n".join(lines)
        if _looks_like_mapping_table(content):
            rows = content
            headers = sorted({str(key) for row in rows for key in row.keys()})
            divider = " | ".join(["---"] * len(headers))
            lines = [
                "| " + " | ".join(headers) + " |",
                "| " + divider + " |",
            ]
            for row in rows:
                values = [self._render_inline_markdown(row.get(header)) for header in headers]
                lines.append("| " + " | ".join(values) + " |")
            return "\n".join(lines)
        if isinstance(content, (list, tuple)):
            return "\n".join(f"- {self._render_inline_markdown(item)}" for item in content)
        return f"```json\n{json.dumps(content, ensure_ascii=False, indent=2)}\n```"

    def _render_content_html(self, content: Any, *, kind: str = "markdown") -> str:
        if content is None:
            return ""
        if isinstance(content, str):
            if kind == "plain":
                return f"<p>{html.escape(content)}</p>"
            return SimpleMarkdownRenderer.to_html(content)
        if isinstance(content, dict):
            rows = "".join(
                f"<tr><th>{html.escape(str(key))}</th><td>{html.escape(_stringify_scalar(value))}</td></tr>"
                for key, value in content.items()
            )
            return f"<table><tbody>{rows}</tbody></table>"
        if _looks_like_mapping_table(content):
            rows = content
            headers = sorted({str(key) for row in rows for key in row.keys()})
            head_html = "".join(f"<th>{html.escape(header)}</th>" for header in headers)
            body_html = "".join(
                "<tr>"
                + "".join(
                    f"<td>{html.escape(_stringify_scalar(row.get(header)))}</td>"
                    for header in headers
                )
                + "</tr>"
                for row in rows
            )
            return f"<table><thead><tr>{head_html}</tr></thead><tbody>{body_html}</tbody></table>"
        if isinstance(content, (list, tuple)):
            items = "".join(f"<li>{html.escape(_stringify_scalar(item))}</li>" for item in content)
            return f"<ul>{items}</ul>"
        return f"<pre><code>{html.escape(json.dumps(content, ensure_ascii=False, indent=2))}</code></pre>"

    def _normalize_format(self, export_format: str) -> str:
        normalized = str(export_format or "").strip().lower()
        if normalized not in {"markdown", "md", "html", "pdf"}:
            raise ValueError("format 仅支持 markdown/html/pdf")
        if normalized == "md":
            return "markdown"
        return normalized

    def _extension_for(self, export_format: str) -> str:
        return "md" if export_format == "markdown" else export_format

    def _render_inline_markdown(self, value: Any) -> str:
        if isinstance(value, (dict, list, tuple)):
            return json.dumps(value, ensure_ascii=False)
        return _stringify_scalar(value)


def _string_or_none(value: Any) -> Optional[str]:
    text = str(value).strip() if value is not None else ""
    return text or None
