# elements.json 字段结构

Agent 从普通起诉状抽取信息后，按本结构写出 `elements.json`。所有字段都应来自用户材料，抽取不到填 `null`。

## 顶层结构

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `case_type` | string | 是 | 案由中文名，如"民间借贷纠纷" |
| `case_type_code` | string | 是 | 案由代码，见 case-types.md |
| `parties` | object | 是 | 含 `plaintiffs` 与 `defendants` 两个数组 |
| `claims` | array | 是 | 诉讼请求，每项含 `item`、`amount`、`amount_cn` |
| `amount_breakdown` | object | 财产类必填 | 本金 / 利息 / 违约金 / 诉请总额的勾稽 |
| `dates` | object | 是 | 各类日期，统一 YYYY-MM-DD |
| `facts` | string | 是 | 事实与理由原文或整理后的叙述 |
| `facts_amounts` | array | 否 | 事实文本中出现的金额；留空则由脚本正则抽取 |
| `evidence` | array | 否 | 证据名称列表 |
| `court` | string | 是 | 管辖法院 |
| `interest_rate` | number | 否 | 约定年利率，如 0.12 表示 12% |
| `arbitration` | object | 劳动争议必填 | 劳动仲裁结果提交情况 |
| `missing_reasons` | array | 否 | 无法抽取的字段路径清单，如 `["parties.defendants.0.id_number"]` |

## parties 数组元素

| 字段 | 类型 | 自然人 | 法人 | 说明 |
|---|---|---|---|---|
| `type` | string | 必填 | 必填 | `natural` 或 `legal` |
| `name` | string | 必填 | 必填 | 姓名 / 名称 |
| `id_number` | string | 必填 | — | 身份证号等 |
| `credit_code` | string | — | 必填 | 统一社会信用代码 |
| `legal_representative` | string | — | 必填 | 法定代表人 |
| `gender` | string | 选填 | — | 男 / 女 |
| `birth_date` | string | 选填 | — | YYYY-MM-DD |
| `address` | string | 必填 | 必填 | 住所地 |
| `phone` | string | 必填 | 选填 | 联系电话 |
| `source` | string | 强烈建议 | 强烈建议 | 原文依据片段 |

## claims 数组元素

| 字段 | 类型 | 说明 |
|---|---|---|
| `item` | string | 诉请事项，如"判令被告偿还借款本金" |
| `amount` | number | 金额数字，精确到分，如 100000.00 |
| `amount_cn` | string | 中文大写，如"壹拾万元整" |
| `calculation` | string | 计算方式，如"本金×年利率12%×2年" |
| `source` | string | 原文依据 |

## amount_breakdown

| 字段 | 类型 | 说明 |
|---|---|---|
| `principal` | number | 本金 |
| `interest` | number | 利息 |
| `penalty` | number | 违约金 / 赔偿金 |
| `total_claimed` | number | 诉请总额，应等于上述三项之和 |

## dates

| 字段 | 说明 |
|---|---|
| `contract_date` | 合同签订日 |
| `incident_date` | 事实发生日（借款日 / 侵权日等） |
| `repayment_deadline` | 约定还款期限 |
| `filing_date` | 起诉日 |
| `marriage_date` | 结婚登记日（离婚纠纷） |
| `birth_dates` | 当事人出生日期数组，用于行为能力提示 |
| `entity_established` | 法人成立日 |
| `source_raw` | 日期的原始表述，便于核对 |

## 溯源规则

- `source` 写原文的短句片段，例如 `"source": "诉状第2行：借款本金人民币100000元"`。
- 关键字段（当事人、金额、日期）缺少 `source` 会被校验器标记为 WARNING。
- 命中占位值且缺少 `source` 的字段会被标记为 ERROR 并拦截。

## 完整示例

见 `examples/sample_valid.json` 与 `examples/sample_invalid.json`。
