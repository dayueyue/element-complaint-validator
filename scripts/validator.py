#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""要素式起诉状质检门禁 (quality gate)。

纯标准库实现，不依赖 python-docx / pandas 等第三方包。
职责：读取 elements.json，执行四类确定性校验，输出 report.md 与 report.json。

四大校验模块：
  1. check_required        必填要素（按案由）
  2. check_amounts         金额格式 / 大小写一致性 / 逻辑勾稽 / 利率提示
  3. check_dates           日期格式 / 时序 / 诉讼时效 / 行为能力
  4. check_antifabrication 占位值 / 无来源 / 自相矛盾

门禁决策：
  PASS                无 ERROR、无 WARNING
  PASS_WITH_WARNINGS  无 ERROR、有 WARNING
  BLOCKED             有 ERROR —— 禁止进入文书生成环节
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, asdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

ERROR = "ERROR"
WARNING = "WARNING"
INFO = "INFO"

SEVERITY_ORDER = {ERROR: 0, WARNING: 1, INFO: 2}
DECISION_LABEL = {
    "PASS": "通过",
    "PASS_WITH_WARNINGS": "通过（附提示）",
    "BLOCKED": "拦截",
}

# 案由 → 追加必填字段路径。代码与 references/case-types.md 保持一致。
CASE_EXTRA_REQUIRED: dict[str, list[tuple[str, str]]] = {
    "private_loan": [
        ("dates.incident_date", "借款发生日期"),
        ("dates.repayment_deadline", "约定还款期限"),
        ("amount_breakdown.principal", "借款本金"),
    ],
    "labor": [
        ("dates.incident_date", "劳动争议发生日期"),
        ("arbitration.status", "劳动仲裁结果提交情况"),
    ],
    "sale": [
        ("dates.contract_date", "买卖合同签订日期"),
        ("amount_breakdown.principal", "合同价款"),
    ],
    "divorce": [
        ("dates.marriage_date", "结婚登记日期"),
        ("facts", "夫妻感情状况事实"),
    ],
    "financial_loan": [
        ("dates.contract_date", "借款合同签订日期"),
        ("amount_breakdown.principal", "贷款本金"),
        ("amount_breakdown.interest", "约定利息"),
    ],
    "general": [],
}

# 疑似伪造的占位值。命中后若同时缺少 source，直接判 ERROR。
PLACEHOLDERS = {
    "1900-01-01", "1900/01/01", "1970-01-01", "0000-00-00",
    "0", "0.0", "0.00", "-1",
    "张三", "李四", "王五", "某某", "某某某", "某",
    "测试", "示例", "sample", "test", "todo", "tbd", "xxx", "xxxx",
    "待补充", "待填写", "略", "无",
}

CN_DIGITS = "零壹贰叁肆伍陆柒捌玖"
CN_UNITS = ["", "拾", "佰", "仟"]
CN_BIG_UNITS = ["", "万", "亿", "兆"]

DATE_FMT = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------

@dataclass
class Issue:
    severity: str
    module: str
    field: str
    message: str
    suggestion: str = ""

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


class Report:
    def __init__(self, case_type: str = "") -> None:
        self.case_type = case_type
        self.issues: list[Issue] = []

    def add(self, severity: str, module: str, field: str,
            message: str, suggestion: str = "") -> None:
        self.issues.append(Issue(severity, module, field, message, suggestion))

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == ERROR]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == WARNING]

    @property
    def infos(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == INFO]

    @property
    def decision(self) -> str:
        if self.errors:
            return "BLOCKED"
        if self.warnings:
            return "PASS_WITH_WARNINGS"
        return "PASS"

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_type": self.case_type,
            "decision": self.decision,
            "decision_label": DECISION_LABEL[self.decision],
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
            "info_count": len(self.infos),
            "issues": [i.to_dict() for i in sorted(
                self.issues, key=lambda x: SEVERITY_ORDER[x.severity])],
        }


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------

def get_path(data: dict[str, Any], path: str) -> Any:
    """按点号路径取值，如 parties.plaintiffs.0.name。"""
    cur: Any = data
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit():
            idx = int(part)
            cur = cur[idx] if idx < len(cur) else None
        else:
            return None
        if cur is None:
            return None
    return cur


def is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    if isinstance(value, (list, dict)):
        return len(value) == 0
    return False


def to_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None


def parse_date(value: Any) -> date | None:
    if not isinstance(value, str) or not DATE_FMT.match(value.strip()):
        return None
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def _cn_under_10000(n: int) -> str:
    s = str(n)
    out = ""
    need_zero = False
    for i, ch in enumerate(s):
        d = int(ch)
        pos = len(s) - 1 - i
        if d == 0:
            need_zero = True
        else:
            if need_zero and out:
                out += "零"
            need_zero = False
            out += CN_DIGITS[d] + CN_UNITS[pos]
    return out


def int_to_cn(n: int) -> str:
    """整数转人民币大写整数部分。"""
    if n == 0:
        return "零"
    groups: list[int] = []
    while n > 0:
        groups.append(n % 10000)
        n //= 10000
    out = ""
    for i in range(len(groups) - 1, -1, -1):
        g = groups[i]
        if g == 0:
            if out and not out.endswith("零"):
                out += "零"
        else:
            out += _cn_under_10000(g) + CN_BIG_UNITS[i]
    return out.strip("零") or "零"


def num_to_cn(amount: Decimal) -> str:
    """金额转人民币大写，如 105000.00 -> 壹拾万伍仟元整。"""
    neg = amount < 0
    d = abs(amount)
    integer = int(d)
    frac = d - integer
    jiao = int((frac * 10).to_integral_value())
    fen = int((frac * 100).to_integral_value()) % 10

    out = int_to_cn(integer) + "元" if integer > 0 else ""
    if jiao == 0 and fen == 0:
        out += "整"
    else:
        if jiao > 0:
            out += CN_DIGITS[jiao] + "角"
        elif fen > 0 and integer > 0:
            out += "零"
        if fen > 0:
            out += CN_DIGITS[fen] + "分"
    return ("负" if neg else "") + out


def normalize_cn(text: str) -> str:
    """归一化中文大写写法差异，便于比对。"""
    return (str(text).strip()
            .replace(" ", "").replace("\u3000", "")
            .replace("圆", "元").replace("〇", "零")
            .replace("两", "贰").replace("貮", "贰"))


def flatten(data: Any, prefix: str = "") -> dict[str, Any]:
    """把嵌套结构摊平成 {路径: 值}，用于占位值扫描。"""
    result: dict[str, Any] = {}
    if isinstance(data, dict):
        for k, v in data.items():
            result.update(flatten(v, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(data, list):
        for idx, v in enumerate(data):
            result.update(flatten(v, f"{prefix}.{idx}"))
    else:
        result[prefix] = data
    return result


def source_of(node: Any) -> str:
    if isinstance(node, dict):
        return str(node.get("source") or "")
    return ""


def has_ancestor_source(values: dict[str, Any], path: str) -> bool:
    """沿字段路径向上逐级查找 source，兼容数组索引层级。"""
    parts = path.split(".")
    while parts:
        parts.pop()
        if not parts:
            break
        candidate = ".".join(parts + ["source"])
        if not is_empty(values.get(candidate)):
            return True
    return False


# ---------------------------------------------------------------------------
# 模块 1：必填要素
# ---------------------------------------------------------------------------

def check_required(data: dict[str, Any], report: Report) -> None:
    base_required = [
        ("case_type", "案由"),
        ("parties.plaintiffs", "原告"),
        ("parties.defendants", "被告"),
        ("claims", "诉讼请求"),
        ("facts", "事实与理由"),
        ("court", "管辖法院"),
        ("dates.filing_date", "起诉日期"),
    ]
    for path, label in base_required:
        if is_empty(get_path(data, path)):
            report.add(ERROR, "check_required", path,
                       f"必填要素缺失：{label}",
                       f"请从原始材料补充「{label}」；确实无法取得的，保留空值并在回复中说明。")

    # 当事人逐项必填
    for role in ("plaintiffs", "defendants"):
        parties = get_path(data, f"parties.{role}") or []
        role_label = "原告" if role == "plaintiffs" else "被告"
        if not isinstance(parties, list):
            report.add(ERROR, "check_required", f"parties.{role}",
                       f"{role_label}列表格式错误，应为数组", "请修正 elements.json 结构。")
            continue
        for idx, party in enumerate(parties):
            base = f"parties.{role}.{idx}"
            if not isinstance(party, dict):
                report.add(ERROR, "check_required", base,
                           f"{role_label}{idx + 1} 不是对象", "请修正 elements.json 结构。")
                continue
            if is_empty(party.get("name")):
                report.add(ERROR, "check_required", f"{base}.name",
                           f"{role_label}{idx + 1} 姓名/名称缺失", "请补充当事人姓名或名称。")
            ptype = party.get("type")
            if ptype == "natural":
                for key, label in (("id_number", "证件号码"),
                                   ("address", "住所地"),
                                   ("phone", "联系电话")):
                    if is_empty(party.get(key)):
                        report.add(ERROR, "check_required", f"{base}.{key}",
                                   f"{role_label}{idx + 1}（自然人）{label}缺失",
                                   f"请补充{label}；自然人当事人为立案必填项。")
            elif ptype == "legal":
                for key, label in (("credit_code", "统一社会信用代码"),
                                   ("address", "住所地"),
                                   ("legal_representative", "法定代表人")):
                    if is_empty(party.get(key)):
                        report.add(ERROR, "check_required", f"{base}.{key}",
                                   f"{role_label}{idx + 1}（法人/组织）{label}缺失",
                                   f"请补充{label}。")
            else:
                report.add(ERROR, "check_required", f"{base}.type",
                           f"{role_label}{idx + 1} 主体类型未标注",
                           "请填写 type：natural（自然人）或 legal（法人/非法人组织）。")

    # 诉讼请求金额
    claims = get_path(data, "claims") or []
    for idx, claim in enumerate(claims):
        if not isinstance(claim, dict):
            continue
        if is_empty(claim.get("amount")):
            report.add(ERROR, "check_required", f"claims.{idx}.amount",
                       f"第 {idx + 1} 项诉讼请求金额缺失",
                       "财产类请求须写明具体金额；非财产类请求请填 0 并在 item 中说明。")

    # 按案由追加
    code = str(data.get("case_type_code") or "general")
    for path, label in CASE_EXTRA_REQUIRED.get(code, CASE_EXTRA_REQUIRED["general"]):
        if is_empty(get_path(data, path)):
            report.add(ERROR, "check_required", path,
                       f"案由「{data.get('case_type') or code}」要求要素缺失：{label}",
                       f"该案由为要素式示范文本必填项，请补充「{label}」。")


# ---------------------------------------------------------------------------
# 模块 2：金额校验
# ---------------------------------------------------------------------------

def check_amounts(data: dict[str, Any], report: Report,
                  lpr: Decimal | None = None) -> None:
    claims = get_path(data, "claims") or []

    # 2.1 单项金额格式与大写一致性
    for idx, claim in enumerate(claims):
        if not isinstance(claim, dict):
            continue
        raw = claim.get("amount")
        if is_empty(raw):
            continue
        amt = to_decimal(raw)
        path = f"claims.{idx}.amount"
        if amt is None:
            report.add(ERROR, "check_amounts", path,
                       f"第 {idx + 1} 项诉请金额不是有效数字：{raw!r}",
                       "请填写纯数字，如 100000.00。")
            continue
        if amt <= 0:
            report.add(ERROR, "check_amounts", path,
                       f"第 {idx + 1} 项诉请金额必须大于 0，当前为 {amt}",
                       "金额为正数；非财产类请求请使用 0 并在 item 中说明。")
        if -amt.as_tuple().exponent > 2:
            report.add(ERROR, "check_amounts", path,
                       f"第 {idx + 1} 项诉请金额小数位超过 2 位：{amt}",
                       "人民币金额精确到分，请四舍五入到两位小数。")

        cn = claim.get("amount_cn")
        if not is_empty(cn):
            expected = num_to_cn(amt)
            if normalize_cn(str(cn)) != normalize_cn(expected):
                report.add(ERROR, "check_amounts", f"claims.{idx}.amount_cn",
                           f"第 {idx + 1} 项诉请金额大写与数字不一致：填「{cn}」，按 {amt} 应为「{expected}」",
                           "请核对中文大写；若为「元整/圆整」等写法差异，请统一为「元整」。")

    # 2.2 勾稽：本金 + 利息 + 违约金 = 诉请总额
    breakdown = get_path(data, "amount_breakdown") or {}
    if isinstance(breakdown, dict) and breakdown:
        parts = {}
        for key, label in (("principal", "本金"), ("interest", "利息"),
                           ("penalty", "违约金/赔偿金")):
            val = to_decimal(breakdown.get(key))
            if val is not None:
                parts[key] = val
            elif not is_empty(breakdown.get(key)):
                report.add(ERROR, "check_amounts", f"amount_breakdown.{key}",
                           f"{label}不是有效数字：{breakdown.get(key)!r}",
                           "请填写纯数字。")

        total = to_decimal(breakdown.get("total_claimed"))
        if total is None:
            report.add(ERROR, "check_amounts", "amount_breakdown.total_claimed",
                       "诉请总额缺失或不是有效数字",
                       "请填写 total_claimed，便于与分项勾稽。")
        elif parts:
            computed = sum(parts.values(), Decimal("0"))
            if abs(computed - total) > Decimal("0.01"):
                report.add(ERROR, "check_amounts", "amount_breakdown.total_claimed",
                           f"金额勾稽不平：分项合计 {computed} ≠ 诉请总额 {total}",
                           "请核对本金、利息、违约金与诉请总额，差额超过 0.01 元须补正。")

        # 2.3 诉请总额与逐项诉请之和
        claim_sum = sum((to_decimal(c.get("amount")) or Decimal("0"))
                        for c in claims if isinstance(c, dict))
        if total is not None and claim_sum > 0 and abs(claim_sum - total) > Decimal("0.01"):
            report.add(ERROR, "check_amounts", "claims",
                       f"诉讼请求逐项合计 {claim_sum} 与诉请总额 {total} 不一致",
                       "请核对 claims 列表与 amount_breakdown.total_claimed。")

    # 2.4 事实段落中的金额与诉请比对
    facts = str(data.get("facts") or "")
    facts_amounts = get_path(data, "facts_amounts")
    if not facts_amounts:
        facts_amounts = [m.replace(",", "") for m in
                         re.findall(r"(\d[\d,]*(?:\.\d{1,2})?)\s*元", facts)]
    claim_values = {to_decimal(c.get("amount")) for c in claims
                    if isinstance(c, dict) and to_decimal(c.get("amount")) is not None}
    unmatched = []
    for raw in facts_amounts or []:
        val = to_decimal(raw)
        if val is None:
            continue
        if not any(abs(val - cv) <= Decimal("0.01") for cv in claim_values if cv is not None):
            unmatched.append(str(val))
    if unmatched:
        report.add(WARNING, "check_amounts", "facts",
                   f"事实与理由中出现金额 {', '.join(unmatched)}，与诉讼请求金额不一致",
                   "请确认是笔误、已偿还部分还是另有计算依据；必要时在事实中说明。")

    # 2.5 利率提示
    rate = to_decimal(get_path(data, "interest_rate"))
    if rate is not None and rate > 0:
        if lpr is not None:
            # lpr 以百分数传入（如 3.45 表示 3.45%），rate 以小数存储（0.24 表示 24%）
            cap = lpr * 4 / Decimal("100")
            if rate > cap:
                report.add(WARNING, "check_amounts", "interest_rate",
                           f"约定利率 {rate * 100}% 高于所提供 LPR 四倍上限 {cap * 100}%",
                           "请核对利息主张；本工具不作法律结论，请由律师判断。")
        else:
            report.add(INFO, "check_amounts", "interest_rate",
                       f"已抽取利率 {rate}，未自动判断上限",
                       "如需校验，运行时传入 --lpr 参数；上限判断仍须律师复核。")


# ---------------------------------------------------------------------------
# 模块 3：日期校验
# ---------------------------------------------------------------------------

DATE_FIELDS = [
    ("dates.contract_date", "合同签订日"),
    ("dates.incident_date", "事实发生日"),
    ("dates.repayment_deadline", "还款期限"),
    ("dates.filing_date", "起诉日"),
    ("dates.marriage_date", "结婚登记日"),
]


def check_dates(data: dict[str, Any], report: Report) -> None:
    parsed: dict[str, date] = {}

    # 3.1 格式合法性
    for path, label in DATE_FIELDS:
        raw = get_path(data, path)
        if is_empty(raw):
            continue
        d = parse_date(raw)
        if d is None:
            report.add(ERROR, "check_dates", path,
                       f"{label}格式非法：{raw!r}，应为 YYYY-MM-DD",
                       "请统一为 YYYY-MM-DD 格式（如 2026-01-15），并确认是真实存在的日期。")
        else:
            parsed[path] = d

    # 3.2 时序：合同日 ≤ 事实发生日 ≤ 还款期限 ≤ 起诉日
    def cmp_pair(left: str, right: str, desc: str) -> None:
        if left in parsed and right in parsed and parsed[left] > parsed[right]:
            report.add(ERROR, "check_dates", right,
                       f"时序倒置：{desc}",
                       f"{left} 为 {parsed[left]}，{right} 为 {parsed[right]}，请核对。")

    cmp_pair("dates.contract_date", "dates.incident_date", "合同签订日晚于事实发生日")
    cmp_pair("dates.incident_date", "dates.repayment_deadline", "事实发生日晚于还款期限")
    cmp_pair("dates.repayment_deadline", "dates.filing_date", "还款期限晚于起诉日")

    filing = parsed.get("dates.filing_date")

    # 3.3 未来事实
    if filing:
        for path, label in (("dates.contract_date", "合同签订日"),
                            ("dates.incident_date", "事实发生日"),
                            ("dates.marriage_date", "结婚登记日")):
            if path in parsed and parsed[path] > filing:
                report.add(ERROR, "check_dates", path,
                           f"{label}晚于起诉日，属于尚未发生的事实",
                           "请核对日期是否填反或使用未来日期。")

    # 3.4 诉讼时效提示（3 年，仅提示不认定中断中止）
    if filing:
        basis_path = ("dates.repayment_deadline"
                      if "dates.repayment_deadline" in parsed
                      else "dates.incident_date")
        basis = parsed.get(basis_path)
        if basis:
            elapsed_days = (filing - basis).days
            if elapsed_days > 3 * 365:
                report.add(WARNING, "check_dates", basis_path,
                           f"距起诉日已 {elapsed_days} 天，超过 3 年",
                           "请核对是否存在诉讼时效中断、中止情形；本工具不作时效认定。")

    # 3.5 民事行为能力提示
    births = get_path(data, "dates.birth_dates") or []
    if filing and isinstance(births, list):
        for idx, raw in enumerate(births):
            b = parse_date(raw)
            if b is None:
                report.add(ERROR, "check_dates", f"dates.birth_dates.{idx}",
                           f"出生日期格式非法：{raw!r}", "请填写 YYYY-MM-DD。")
                continue
            adult_day = date(b.year + 18, b.month, b.day)
            if adult_day > filing:
                report.add(WARNING, "check_dates", f"dates.birth_dates.{idx}",
                           f"当事人起诉时未满 18 周岁（出生 {b}）",
                           "请核对是否需由法定代理人代为诉讼。")

    # 3.6 法人成立日晚于签约日
    established = parse_date(get_path(data, "dates.entity_established"))
    contract = parsed.get("dates.contract_date")
    if established and contract and established > contract:
        report.add(ERROR, "check_dates", "dates.entity_established",
                   f"法人成立日 {established} 晚于合同签订日 {contract}",
                   "主体尚未成立却签订合同，请核对主体信息或签约日期。")


# ---------------------------------------------------------------------------
# 模块 4：虚构风险校验
# ---------------------------------------------------------------------------

def check_antifabrication(data: dict[str, Any], report: Report) -> None:
    values = flatten(data)

    # 4.1 占位值扫描
    for path, value in values.items():
        if path.endswith(".source") or path.endswith(".source_raw") or path == "case_type":
            continue
        if isinstance(value, str) and value.strip().lower() in PLACEHOLDERS:
            has_source = has_ancestor_source(values, path)
            severity = WARNING if has_source else ERROR
            report.add(severity, "check_antifabrication", path,
                       f"字段命中疑似占位值：{value!r}",
                       "占位值不等于事实。如确为真实信息，请补充 source 原文依据；否则留空。")

    # 4.2 关键字段缺少 source
    critical_prefixes = ("parties.", "claims.", "amount_breakdown.", "dates.")
    for path, value in values.items():
        if not path.startswith(critical_prefixes):
            continue
        if path.endswith((".source", ".source_raw", ".type")):
            continue
        if isinstance(value, (dict, list)) or is_empty(value):
            continue
        if not has_ancestor_source(values, path):
            report.add(WARNING, "check_antifabrication", path,
                       f"字段值 {value!r} 缺少 source 原文依据",
                       "请补充 source，指向原始材料中的具体表述。")

    # 4.3 missing_reasons 与字段值自相矛盾
    missing = get_path(data, "missing_reasons") or []
    if isinstance(missing, list):
        for item in missing:
            token = str(item).strip().lstrip(".")
            if not token:
                continue
            # 支持完整路径或字段名片段
            candidates = [k for k in values if k == token or k.endswith("." + token)]
            for k in candidates:
                if not is_empty(values[k]) and not k.endswith((".source", ".source_raw")):
                    report.add(ERROR, "check_antifabrication", k,
                               f"missing_reasons 声明「{item}」缺失，但该字段已有值 {values[k]!r}",
                               "删除该 missing_reasons 条目，或清空字段值——二者只能取其一。")


# ---------------------------------------------------------------------------
# 报告生成
# ---------------------------------------------------------------------------

def render_markdown(report: Report, input_name: str) -> str:
    lines = [
        "# 要素式起诉状质检报告",
        "",
        f"- 输入文件：`{input_name}`",
        f"- 案由：{report.case_type or '未标注'}",
        f"- 门禁结论：**{report.decision}（{DECISION_LABEL[report.decision]}）**",
        f"- 统计：ERROR {len(report.errors)} 项 / WARNING {len(report.warnings)} 项 / INFO {len(report.infos)} 项",
        "",
    ]
    if report.decision == "BLOCKED":
        lines += ["> **门禁未放行**：存在必须补正项（ERROR）。请先补齐材料，禁止生成文书。", ""]
    elif report.decision == "PASS_WITH_WARNINGS":
        lines += ["> **附提示放行**：无必须补正项，但请逐条核对下列建议后再生成文书。", ""]
    else:
        lines += ["> **校验通过**：未发现必须补正项或建议核对项。", ""]

    groups = [
        (ERROR, "必须补正（ERROR）"),
        (WARNING, "建议核对（WARNING）"),
        (INFO, "提示信息（INFO）"),
    ]
    for severity, title in groups:
        items = [i for i in report.issues if i.severity == severity]
        if not items:
            continue
        lines += [f"## {title}", "",
                  "| 模块 | 字段 | 问题 | 处理建议 |",
                  "| --- | --- | --- | --- |"]
        for i in items:
            msg = i.message.replace("|", "\\|")
            sug = i.suggestion.replace("|", "\\|")
            lines.append(f"| `{i.module}` | `{i.field}` | {msg} | {sug} |")
        lines.append("")

    lines += [
        "## 免责声明",
        "",
        "本报告仅执行格式完整性、数值一致性、时间逻辑的机械校验，不构成法律意见。",
        "校验通过不代表诉讼请求成立、证据充分或符合特定法院的立案要求。",
        "输出文书为候选稿，必须由律师或当事人逐项复核后方可使用。",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="要素式起诉状质检门禁：必填要素 / 金额 / 日期 / 虚构风险校验")
    parser.add_argument("--input", required=True, help="elements.json 路径")
    parser.add_argument("--report", default="report.md", help="Markdown 报告输出路径")
    parser.add_argument("--json", dest="json_out", default="report.json",
                        help="JSON 报告输出路径")
    parser.add_argument("--lpr", default=None,
                        help="起诉时一年期 LPR（如 3.45），用于利率四倍提示；可选")
    args = parser.parse_args(argv)

    input_path = Path(args.input)
    if not input_path.exists():
        print(f"[错误] 输入文件不存在：{input_path}", file=sys.stderr)
        return 2

    try:
        data = json.loads(input_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"[错误] JSON 解析失败：{exc}", file=sys.stderr)
        return 2

    if not isinstance(data, dict):
        print("[错误] elements.json 根节点必须是对象", file=sys.stderr)
        return 2

    lpr = to_decimal(args.lpr) if args.lpr else None
    report = Report(str(data.get("case_type") or ""))

    check_required(data, report)
    check_amounts(data, report, lpr)
    check_dates(data, report)
    check_antifabrication(data, report)

    Path(args.report).write_text(render_markdown(report, input_path.name),
                                 encoding="utf-8")
    Path(args.json_out).write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")

    print(f"门禁结论：{report.decision}")
    print(f"ERROR {len(report.errors)} / WARNING {len(report.warnings)} / INFO {len(report.infos)}")
    print(f"报告：{args.report}、{args.json_out}")
    if report.decision == "BLOCKED":
        print("[拦截] 存在必须补正项，禁止生成文书。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
