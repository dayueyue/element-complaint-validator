# 演示材料：从原始起诉状到门禁输出

本目录包含两套完整的**真实运行**样例，展示从原始起诉状到要素式起诉状 docx 的完整流程：

| 文件 | 阶段 | 说明 |
|---|---|---|
| `01_原始起诉状.md` | 输入 | 用户提供的普通（叙述式）民事起诉状 |
| `02_elements.json` | Agent 抽取 | LLM 按 schema 整理的结构化要素，含 `source` 溯源 |
| `03_质检报告.md` / `.json` | 门禁输出 | `validator.py` 实际生成的报告（非手工编写） |
| `04_要素式起诉状.docx` | 文书输出 | 门禁通过后由 `generate_complaint.py` 生成；被拦截的案例无此文件 |

运行命令（在 `examples/demo/` 目录下）：

```bash
python3 ../../scripts/validator.py \
  --input case_a_pass/02_elements.json \
  --report case_a_pass/03_质检报告.md \
  --json case_a_pass/03_质检报告.json \
  --lpr 3.45

python3 ../../scripts/validator.py \
  --input case_b_block/02_elements.json \
  --report case_b_block/03_质检报告.md \
  --json case_b_block/03_质检报告.json \
  --lpr 3.45

# 门禁通过后生成文书（案例 A）
python3 ../../scripts/generate_complaint.py \
  --input case_a_pass/02_elements.json \
  --gate case_a_pass/03_质检报告.json \
  --out case_a_pass/04_要素式起诉状.docx

# 案例 B 尝试生成会被拒绝（验证门禁联动）
python3 ../../scripts/generate_complaint.py \
  --input case_b_block/02_elements.json \
  --gate case_b_block/03_质检报告.json \
  --out case_b_block/04_要素式起诉状.docx
```

---

## 案例 A：合格起诉状 → PASS

`case_a_pass/`：字段齐全、金额勾稽平衡、日期时序正确、每个关键字段都有 `source`。

**门禁结论**：`PASS`（ERROR 0 / WARNING 0 / INFO 0），退出码 0，放行并生成 `04_要素式起诉状.docx`。

生成的 docx 按最高法法〔2024〕46号示范文本格式排版：标题「民事起诉状」+ 案由、说明、★特别提示★、当事人信息、诉讼请求和依据、约定管辖和诉讼保全、事实和理由、具状人落款，共 4 个表格；未提供的要素留空，命中的勾选项打 `√`，文末附"候选稿、须复核"免责声明。可用 Word / WPS 打开。

格式来自 `assets/templates/official_templates.json`（静态 JSON 模板，不需要数据库）；换案由只需改 `case_type_code`，生成器会自动选用对应官方要素行。

展示要点：这是一份干净输入。`02_elements.json` 里每个当事人、金额、日期都带 `source` 字段，且利息 `5000 = 100000 × 5% × 1年` 与诉请总额 `105000 = 100000 + 5000` 完全勾稽。

## 案例 B：问题起诉状 → BLOCKED

`case_b_block/`：原始起诉状信息残缺（无证件号、无电话、无住所地、无管辖法院），LLM 抽取时又产生了金额勾稽错误和日期矛盾。

**门禁结论**：`BLOCKED`（ERROR 10 / WARNING 5），退出码 1，禁止生成文书。再次运行 `generate_complaint.py` 会被门禁二次拦截（退出码 3），因此本案例**没有** `04_要素式起诉状.docx`。

拦截的 10 项 ERROR：

| 来源 | 问题 |
|---|---|
| 必填要素 | 管辖法院缺失 |
| 必填要素 | 原告证件号码、联系电话缺失 |
| 必填要素 | 被告统一社会信用代码、住所地、法定代表人缺失 |
| 金额校验 | 勾稽不平：本金 100000 + 利息 8000 + 违约金 5000 = 113000，但诉请总额写 105000 |
| 日期校验 | `2024-13-45` 是非法日期（13 月 45 日） |
| 日期校验 | 事实发生日（2026-12-30）晚于还款期限（2023-05-01），时序倒置 |
| 日期校验 | 事实发生日晚于起诉日，属于未来事实 |

提示的 5 项 WARNING：

| 来源 | 问题 |
|---|---|
| 金额校验 | 事实中的 8000 元利息与诉请金额不一致 |
| 金额校验 | 约定利率 24% 超过 LPR 四倍上限 13.8% |
| 日期校验 | 距起诉已超 3 年，提示诉讼时效 |
| 日期校验 | 当事人未满 18 周岁，提示法定代理人 |
| 虚构风险 | 姓名字段命中占位值"张三" |

展示要点：这份起诉状如果直接交给 LLM 生成 docx，会产出一份格式漂亮但内容全是问题的诉状。门禁在生成前就把它拦下了，并逐条给出补正建议——这正是"质检门禁"相对普通转换器的价值。

---

**注意**：`03_质检报告.md`/`.json` 和案例 A 的 `04_要素式起诉状.docx` 都是脚本真实运行的产物。每次修改校验规则或模板文件后重新运行命令，产物会自动更新，不会出现"文档说一套、代码做一套"的情况。
