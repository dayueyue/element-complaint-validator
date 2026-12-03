# 案由代码与追加必填要素

`case_type_code` 决定校验器额外要求哪些要素。这些追加项来自最高人民法院要素式起诉状示范文本的字段设计。

| 代码 | 案由 | 追加必填字段 |
|---|---|---|
| `private_loan` | 民间借贷纠纷 | `dates.incident_date`（借款发生日）、`dates.repayment_deadline`（还款期限）、`amount_breakdown.principal`（借款本金） |
| `financial_loan` | 金融借款合同纠纷 | `dates.contract_date`、`amount_breakdown.principal`、`amount_breakdown.interest` |
| `labor` | 劳动争议 | `dates.incident_date`、`arbitration.status`（仲裁结果提交情况） |
| `sale` | 买卖合同纠纷 | `dates.contract_date`、`amount_breakdown.principal` |
| `divorce` | 离婚纠纷 | `dates.marriage_date`、`facts`（感情状况） |
| `general` | 其他 / 未命中 | 仅通用必填项 |

## 通用必填项（所有案由）

案由、原告、被告、当事人姓名/名称、主体类型、证件号或统一社会信用代码、住所地、联系方式、诉讼请求、事实与理由、管辖法院、起诉日期。

## 案由识别提示

Agent 应按以下优先级判定：

1. 原告诉状标题明确写出的案由。
2. 诉讼请求中的法律行为（还款 / 交货 / 离婚 / 劳动报酬）。
3. 事实与理由中的关键事实。

无法判定填 `general`，并在 `missing_reasons` 加入 `case_type_code`。校验器不会替 Agent 猜案由。
