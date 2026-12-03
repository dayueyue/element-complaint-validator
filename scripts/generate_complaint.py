#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""要素式起诉状生成器（按最高法示范文本格式）。

在门禁通过后，把 elements.json 渲染成官方表格化的要素式起诉状 docx。

设计要点：
  - 纯 Python 标准库：docx 本质是 zip + OOXML，直接构造，零第三方依赖。
  - 门禁联动：传入 --gate report.json，若 decision 为 BLOCKED 则拒绝生成。
  - 格式来源：assets/templates/official_templates.json 收录法〔2024〕46号
    示范文本的要素行；模板是静态文件，不需要数据库。
  - 忠实填空：只写入 elements.json 里已有的值，不虚构；未提供的字段留空。
  - 勾选项保留 □，命中的项打 √。

用法：
  python3 scripts/generate_complaint.py \\
    --input elements.json \\
    --gate report.json \\
    --out 要素式起诉状.docx
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
TEMPLATE_PATH = (Path(__file__).resolve().parent.parent / "assets" / "templates"
                 / "official_templates.json")
PLACEHOLDER = re.compile(r"\{\{([^{}]+)\}\}")


# ---------------------------------------------------------------------------
# OOXML 基础工具
# ---------------------------------------------------------------------------

def fmt_amount(value: Any) -> str:
    """金额显示：整数不带小数点，小数保留两位。"""
    from decimal import Decimal, InvalidOperation
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return str(value)
    if d == d.to_integral_value():
        return str(int(d))
    return f"{d:.2f}"


def esc(text: Any) -> str:
    """XML 文本转义。"""
    s = str(text) if text is not None else ""
    return (s.replace("&", "&amp;").replace("<", "&lt;")
             .replace(">", "&gt;").replace('"', "&quot;"))


def run(text: Any, *, bold: bool = False, size: int = 21,
        font: str = "宋体", color: str | None = None) -> str:
    """生成一个 w:r 文本运行。size 为半点，21 = 10.5pt。"""
    rpr = [f'<w:rFonts w:ascii="{font}" w:hAnsi="{font}" w:eastAsia="{font}"/>']
    if bold:
        rpr.append("<w:b/>")
    rpr.append(f'<w:sz w:val="{size}"/>')
    if color:
        rpr.append(f'<w:color w:val="{color}"/>')
    return (f'<w:r><w:rPr>{"".join(rpr)}</w:rPr>'
            f'<w:t xml:space="preserve">{esc(text)}</w:t></w:r>')


def para(text: Any = "", *, bold: bool = False, size: int = 21,
         align: str | None = None, font: str = "宋体",
         color: str | None = None, space_after: int = 0) -> str:
    """生成一个段落。"""
    ppr = []
    if align:
        ppr.append(f'<w:jc w:val="{align}"/>')
    if space_after:
        ppr.append(f'<w:spacing w:after="{space_after}"/>')
    ppr_xml = f"<w:pPr>{''.join(ppr)}</w:pPr>" if ppr else ""
    body = run(text, bold=bold, size=size, font=font, color=color) if text != "" else ""
    return f"<w:p>{ppr_xml}{body}</w:p>"


def cell(text: Any, width: int, *, bold: bool = False, size: int = 21,
         align: str | None = None, span: int = 1) -> str:
    """生成一个表格单元格。span 为横向合并列数。"""
    tcpr = [f'<w:tcW w:w="{width}" w:type="dxa"/>']
    if span > 1:
        tcpr.append(f'<w:gridSpan w:val="{span}"/>')
    tcpr.append('<w:vAlign w:val="center"/>')
    ppr = f'<w:jc w:val="{align}"/>' if align else ""
    return (f'<w:tc><w:tcPr>{"".join(tcpr)}</w:tcPr>'
            f'<w:p><w:pPr>{ppr}</w:pPr>'
            f'{run(text, bold=bold, size=size)}</w:p></w:tc>')


def table(rows: list[list[str]], widths: list[int]) -> str:
    """生成带全边框的表格。rows 为单元格 XML 字符串矩阵。"""
    borders = "".join(
        f'<w:{edge} w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        for edge in ("top", "left", "bottom", "right", "insideH", "insideV"))
    tblpr = ('<w:tblPr><w:tblW w:w="0" w:type="auto"/>'
             f'<w:tblBorders>{borders}</w:tblBorders></w:tblPr>')
    grid = "<w:tblGrid>" + "".join(
        f'<w:gridCol w:w="{w}"/>' for w in widths) + "</w:tblGrid>"
    trs = "".join(f"<w:tr>{''.join(row)}</w:tr>" for row in rows)
    return f"<w:tbl>{tblpr}{grid}{trs}</w:tbl>"


# ---------------------------------------------------------------------------
# 官方模板渲染
# ---------------------------------------------------------------------------

LABEL_W = 1800
VALUE_W = 7200
TOTAL_W = LABEL_W + VALUE_W


def cell_multiline(text: Any, width: int, *, bold: bool = False, size: int = 21,
                   align: str | None = None, span: int = 1) -> str:
    """支持换行的单元格；官方模板一个要素常占多行。"""
    tcpr = [f'<w:tcW w:w="{width}" w:type="dxa"/>']
    if span > 1:
        tcpr.append(f'<w:gridSpan w:val="{span}"/>')
    tcpr.append('<w:vAlign w:val="center"/>')
    ppr = f'<w:jc w:val="{align}"/>' if align else ""
    lines = str(text if text is not None else "").split("\n") or [""]
    ps = "".join(f'<w:p><w:pPr>{ppr}</w:pPr>{run(line, bold=bold, size=size)}</w:p>'
                 for line in lines)
    return f'<w:tc><w:tcPr>{"".join(tcpr)}</w:tcPr>{ps}</w:tc>'


def resolve(data: dict[str, Any], path: str, local: dict[str, Any] | None = None) -> Any:
    """按点分路径取值；单段路径优先从 local（当事人对象）取。"""
    keys = path.split(".")
    cur: Any = local if (local is not None and len(keys) == 1) else data
    if (local is None and len(keys) == 1 and isinstance(data, dict)
            and keys[0] not in data):
        derived = data.get("_derived") or {}
        if keys[0] in derived:
            return derived[keys[0]]
    for key in keys:
        if isinstance(cur, dict):
            cur = cur.get(key)
        elif isinstance(cur, list) and key.isdigit():
            idx = int(key)
            cur = cur[idx] if idx < len(cur) else None
        else:
            return None
    return cur


def fmt_date(value: Any) -> str:
    """ISO 日期转『YYYY年M月D日』；非日期原样返回。"""
    if value in (None, ""):
        return ""
    s = str(value)
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        return f"{int(m.group(1))}年{int(m.group(2))}月{int(m.group(3))}日"
    return s


def with_derived(data: dict[str, Any]) -> dict[str, Any]:
    """预计算模板里需要的派生字段，避免把格式化逻辑写进模板。"""
    enriched = dict(data)
    derived: dict[str, Any] = {}
    dates = dict(data.get("dates") or {})
    if not dates.get("as_of_date") and dates.get("filing_date"):
        dates["as_of_date"] = dates["filing_date"]
    enriched["dates"] = dates
    claims = data.get("claims") or []
    lines = []
    for idx, c in enumerate(claims, 1):
        line = f"{idx}. {c.get('item') or ''}"
        if c.get("amount") is not None:
            line += f" {fmt_amount(c['amount'])} 元"
        if c.get("amount_cn"):
            line += f"（{c['amount_cn']}）"
        lines.append(line.strip())
    derived["claims_text"] = "\n".join(lines)
    evidence = data.get("evidence") or []
    derived["evidence_text"] = ("\n".join(f"{i}. {e}" for i, e in enumerate(evidence, 1))
                                if evidence else "")
    rate = data.get("interest_rate")
    if rate is not None:
        try:
            r = float(rate)
            derived["interest_rate_pct"] = fmt_amount(r * 100 if r < 1 else r)
            derived["rate_mark"] = "√"
        except (TypeError, ValueError):
            derived["rate_mark"] = "□"
    else:
        derived["rate_mark"] = "□"
    deadline, filing = dates.get("repayment_deadline"), dates.get("filing_date")
    if deadline and filing and str(deadline)[:10] <= str(filing)[:10]:
        derived["due_yes"], derived["due_no"] = "√", "□"
        derived["overdue_yes"], derived["overdue_no"] = "√", "□"
    else:
        derived["due_yes"], derived["due_no"] = "□", "√"
        derived["overdue_yes"], derived["overdue_no"] = "□", "√"
    enriched["_derived"] = derived
    return enriched


def fill_hint(hint: str, data: dict[str, Any],
              local: dict[str, Any] | None = None) -> str:
    """替换模板占位符：{{path}} / {{amount:path}} / {{date:path}} /
    {{check:path=value}} / {{n:path}}。"""
    def repl(match: re.Match[str]) -> str:
        spec = match.group(1).strip()
        if spec.startswith("amount:"):
            v = resolve(data, spec[7:], local)
            return fmt_amount(v) if v not in (None, "") else ""
        if spec.startswith("date:"):
            return fmt_date(resolve(data, spec[5:], local))
        if spec.startswith("check:"):
            body = spec[6:]
            if "=" in body:
                path, expected = body.split("=", 1)
                return "√" if str(resolve(data, path, local)) == expected else "□"
            return "□"
        if spec.startswith("n:"):
            v = resolve(data, spec[2:], local)
            if isinstance(v, list):
                return "\n".join(f"{i}. {x}" for i, x in enumerate(v, 1))
            return str(v or "")
        v = resolve(data, spec, local)
        if v is None:
            return ""
        if isinstance(v, list):
            return "、".join(str(x) for x in v)
        if isinstance(v, bool):
            return "是" if v else "否"
        return str(v)
    return PLACEHOLDER.sub(repl, hint)


def load_template(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"模板文件不存在：{p}")
    return json.loads(p.read_text(encoding="utf-8"))


def case_config(tpl: dict[str, Any], code: str | None) -> dict[str, Any]:
    """取案由配置；支持 extends 复用同类模板，并应用行级覆盖。"""
    cases = tpl.get("case_types") or {}
    cfg = dict(cases.get(code) or cases.get("general") or {})
    base_code = cfg.get("extends")
    if base_code and base_code in cases:
        base = dict(cases[base_code])
        base.update(cfg)
        overrides = cfg.get("row_overrides") or {}
        sections = []
        for sec in base.get("sections") or []:
            new_sec = dict(sec)
            new_sec["rows"] = [
                dict(row, hint=overrides.get(row.get("label"), row.get("hint", "")))
                for row in sec.get("rows") or []
            ]
            sections.append(new_sec)
        base["sections"] = sections
        cfg = base
    return cfg


def party_rows(data: dict[str, Any], common: dict[str, Any]) -> list[list[str]]:
    """按实际当事人类型生成官方当事人信息行。"""
    rows: list[list[str]] = []
    parties = data.get("parties") or {}
    templates = {"natural": common.get("party_natural", ""),
                 "legal": common.get("party_legal", "")}
    for role, key in (("原告", "plaintiffs"), ("被告", "defendants"),
                      ("第三人", "third_parties")):
        for p in parties.get(key) or []:
            natural = p.get("type") == "natural"
            hint = fill_hint(templates["natural" if natural else "legal"], data, local=p)
            label = f"{role}({'自然人' if natural else '法人、非法人组织'})"
            rows.append([cell(label, LABEL_W, bold=True),
                         cell_multiline(hint, VALUE_W)])
    for label, key in (
        ("委托诉讼代理人", "agent"),
        ("送达地址(所填信息除书面特别声明更改外，适用于案件一审、二审、再审所有后续程序)及收件人、电话", "delivery"),
        ("是否接受电子送达", "electronic"),
    ):
        rows.append([cell(label, LABEL_W, bold=True),
                     cell_multiline(fill_hint(common.get(key, ""), data), VALUE_W)])
    return rows


def build_body(data: dict[str, Any], tpl: dict[str, Any],
               cfg: dict[str, Any]) -> str:
    """构建 document.xml 的 body 内容；结构对齐法〔2024〕46号示范文本。"""
    parts: list[str] = []
    enriched = with_derived(data)
    common = tpl.get("common") or {}

    parts.append(para("民事起诉状", bold=True, size=36, align="center",
                      font="黑体", space_after=60))
    subtitle = cfg.get("subtitle") or (
        f"（{data.get('case_type')}）" if data.get("case_type") else "")
    if subtitle:
        parts.append(para(subtitle, bold=True, size=28, align="center",
                          font="黑体", space_after=160))

    parts.append(para("说明：", bold=True, size=21))
    for line in (common.get("intro_prefix") or []) + [cfg.get("intro_case", "")]:
        if line:
            parts.append(para(line, size=21))
    parts.append(para("", space_after=60))
    for line in (common.get("special_note") or "").split("\n"):
        if line:
            parts.append(para(line, bold="★特别提示★" in line, size=21))
    parts.append(para("", space_after=100))

    for sec in cfg.get("sections") or []:
        rows: list[list[str]] = [[cell(sec["name"], TOTAL_W, bold=True, span=2)]]
        if sec.get("note"):
            rows.append([cell(sec["note"], TOTAL_W, span=2)])
        if sec.get("auto") == "parties":
            rows += party_rows(enriched, common)
        else:
            for item in sec.get("rows") or []:
                hint = fill_hint(item.get("hint", ""), enriched)
                rows.append([cell(item["label"], LABEL_W, bold=True),
                             cell_multiline(hint, VALUE_W)])
        parts.append(table(rows, [LABEL_W, VALUE_W]))
        parts.append(para("", space_after=60))

    filing = (data.get("dates") or {}).get("filing_date")
    parts.append(para("具状人(签字、盖章):", align="right", size=21))
    parts.append(para(f"日期：{fmt_date(filing)}", align="right", size=21))
    parts.append(para("", space_after=80))
    parts.append(para("—— 本文件由 AI 辅助生成，为候选稿 ——", size=18,
                      align="center", color="808080"))
    parts.append(para("仅完成格式与一致性校验，不构成法律意见，须经律师或当事人复核后方可使用。",
                      size=18, align="center", color="808080"))
    return "".join(parts)


def build_document_xml(body: str) -> str:
    sect = ('<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
            '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
            'w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>')
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document xmlns:w="{W}"><w:body>{body}{sect}</w:body></w:document>')


# ---------------------------------------------------------------------------
# docx 打包
# ---------------------------------------------------------------------------

CONTENT_TYPES = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>'''

RELS = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>'''

DOC_RELS = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>'''

STYLES = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          f'<w:styles xmlns:w="{W}">'
          '<w:docDefaults><w:rPrDefault><w:rPr>'
          '<w:rFonts w:ascii="宋体" w:hAnsi="宋体" w:eastAsia="宋体"/>'
          '<w:sz w:val="21"/></w:rPr></w:rPrDefault></w:docDefaults>'
          '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
          '<w:name w:val="Normal"/></w:style></w:styles>')


def core_props() -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties '
            'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f'<dc:title>要素式起诉状</dc:title>'
            f'<dc:creator>element-complaint-validator</dc:creator>'
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
            '</cp:coreProperties>')


APP_PROPS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
             '<Application>element-complaint-validator</Application></Properties>')


def write_docx(data: dict[str, Any], out_path: Path,
               template_path: str | Path = TEMPLATE_PATH) -> None:
    tpl = load_template(template_path)
    cfg = case_config(tpl, data.get("case_type_code"))
    body = build_body(data, tpl, cfg)
    document = build_document_xml(body)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/document.xml", document)
        z.writestr("word/_rels/document.xml.rels", DOC_RELS)
        z.writestr("word/styles.xml", STYLES)
        z.writestr("docProps/core.xml", core_props())
        z.writestr("docProps/app.xml", APP_PROPS)


# ---------------------------------------------------------------------------
# 门禁联动
# ---------------------------------------------------------------------------

def check_gate(gate_path: str | None) -> tuple[bool, str]:
    """返回 (是否放行, 说明)。"""
    if not gate_path:
        return True, "未提供门禁报告，跳过门禁检查"
    path = Path(gate_path)
    if not path.exists():
        return False, f"门禁报告不存在：{path}"
    try:
        gate = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return False, f"门禁报告解析失败：{exc}"
    decision = gate.get("decision")
    if decision == "BLOCKED":
        errs = gate.get("error_count", "?")
        return False, f"门禁未放行（BLOCKED，{errs} 项 ERROR），禁止生成文书"
    return True, f"门禁结论：{decision}"


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="要素式起诉状生成器：elements.json → 表格化 docx（受门禁控制）")
    parser.add_argument("--input", required=True, help="elements.json 路径")
    parser.add_argument("--gate", default=None,
                        help="门禁报告 report.json 路径；BLOCKED 时拒绝生成")
    parser.add_argument("--out", required=True, help="输出 docx 路径")
    parser.add_argument("--template", default=str(TEMPLATE_PATH),
                        help="官方模板注册表路径（默认 assets/templates/official_templates.json）")
    args = parser.parse_args(argv)

    ok, msg = check_gate(args.gate)
    print(f"[门禁检查] {msg}")
    if not ok:
        print("[拒绝] 未通过门禁，文书生成终止。", file=sys.stderr)
        return 3

    src = Path(args.input)
    if not src.exists():
        print(f"[错误] 输入文件不存在：{src}", file=sys.stderr)
        return 2
    try:
        data = json.loads(src.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"[错误] JSON 解析失败：{exc}", file=sys.stderr)
        return 2
    if not isinstance(data, dict):
        print("[错误] elements.json 根节点必须是对象", file=sys.stderr)
        return 2

    out = Path(args.out)
    try:
        write_docx(data, out, args.template)
    except (OSError, json.JSONDecodeError, KeyError) as exc:
        print(f"[错误] 模板加载或渲染失败：{exc}", file=sys.stderr)
        return 2
    cfg = case_config(load_template(args.template), data.get("case_type_code"))
    print(f"[生成] 要素式起诉状已输出：{out}（格式：{cfg.get('subtitle') or '通用骨架'}）")
    print("[提示] 本文件为候选稿，须经律师或当事人复核后方可使用。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
