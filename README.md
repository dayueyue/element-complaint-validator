# 要素式起诉状检查+一键转换

本skill功能：把普通起诉状转换为要素式起诉状。转换前先检验必填要素、金额计算、日期逻辑。发现以上部分有错误就拦截，不直接生成文书，无问题再输出要素式起诉状。

## 需求背景

2024 年 3 月 4 日，最高人民法院、司法部、中华全国律师协会联合印发法〔2024〕46 号文，发布《部分案件民事起诉状、答辩状示范文本（试行）》，覆盖民间借贷、离婚、买卖合同、金融借款等 11 类常见民事纠纷，采用表格化、要素化的方式，让当事人按项填写诉讼请求、争议事实与证据。

**本项目的文书格式以该 2024 年试行版为唯一依据**，完整收录其中 5 类起诉状的官方要素行，其余案由使用相同章节结构的通用骨架。2025 年推广的 67 类示范文本不在本项目范围内，请勿将本项目输出视为 2025 版格式。

要素式文书的价值在于把诉讼请求、事实理由、证据逐一结构化，让法官快速锁定争议焦点。

已有的开源 skill 大多解决转换格式的问题，本skill增加了转换时确认起诉状内容是否有错误。

## 差异化设计

| 同类工具                   | 本项目                     |
| ---------------------- | ----------------------- |
| LLM 抽取 + LLM 直接生成 docx | LLM 只抽取，代码做校验，两层分离      |
| 关注格式是否成功转换             | 关注内容真实性：金额计算、日期的逻辑、虚构风险 |
| 出错不提示                  | 出错会拦截并输出报告              |
| 无溯源要求                  | 每个关键字段必须有 `source` 原文依据 |

核心理念：**数值比较、日期运算、大小写转换这类确定性任务交给代码；语义理解交给 LLM。**

## 核心校验内容

1. **必填内容**：按案由检查当事人信息、诉请金额、事实理由、管辖法院等；民间借贷额外要求借款日与还款期限，劳动争议要求有仲裁结果提交。
2. **金额校验**：正数与小数位、中文大写与数字一致、本金+利息+违约金=诉请总额、事实段落金额与诉请比对、利率四倍 LPR 提示。
3. **日期校验**：YYYY-MM-DD 格式与真实性、合同日 ≤ 事实日 ≤ 还款期 ≤ 起诉日、未来事实、3 年诉讼时效提示、未成年人行为能力提示、法人成立后签约。
4. **虚构风险**：扫描 `1900-01-01`、`0`、`张三`、`某某`、`待补充` 等占位值；检查关键字段是否有 `source`；检测 `missing_reasons` 声明缺失却已有值的自相矛盾。

## 项目结构

```
element-complaint-validator/
├── SKILL.md                       # Skill 主文件（触发条件、工作流、铁律）
├── references/
│   ├── schema.md                  # elements.json 字段结构
│   ├── case-types.md              # 案由代码与追加必填要素
│   └── validation-rules.md        # 完整校验规则
├── assets/templates/
│   └── official_templates.json    # 最高法示范文本模板注册表（静态 JSON，非数据库）
├── scripts/
│   ├── validator.py               # 门禁主脚本，纯标准库
│   └── generate_complaint.py      # 文书生成脚本，受门禁控制，按官方模板渲染
├── examples/
│   ├── sample_valid.json          # 合格样例 → PASS
│   ├── sample_invalid.json        # 问题样例 → BLOCKED
│   └── demo/                      # 完整演示：原始起诉状 → 抽取 → 门禁 → docx
│       ├── README.md              # 演示说明
│       ├── case_a_pass/           # 案例 A：合格 → PASS → 生成 docx
│       └── case_b_block/          # 案例 B：问题 → BLOCKED → 拒绝生成
```

## 用法

### 在 Agent 中

把 `SKILL.md` 放入 Agent 的 skills 目录。当用户上传起诉状要求转换时：

1. Agent 按 `references/schema.md` 抽取要素，写出 `elements.json`（每个字段带 `source`）。
2. 运行门禁：

```bash
python scripts/validator.py \
  --input elements.json \
  --report report.md \
  --json report.json
```

3. 根据门禁结论决策：

| 结论                   | 含义                | 动作              |
| -------------------- | ----------------- | --------------- |
| `PASS`               | 无 ERROR 无 WARNING | 可进入文书生成         |
| `PASS_WITH_WARNINGS` | 有 WARNING         | 原文转述提示项，确认后生成   |
| `BLOCKED`            | 有 ERROR           | **停止生成**，列出待补字段 |

脚本退出码：`0` = 放行，`1` = 拦截，`2` = 输入错误。方便接入 CI 或上层流程。

4. 门禁通过后生成要素式起诉状：

```bash
python scripts/generate_complaint.py \
  --input elements.json \
  --gate report.json \
  --out 要素式起诉状.docx
```

生成脚本会二次核对门禁报告：`BLOCKED` 时拒绝生成（退出码 3）。输出按最高法示范文本格式排版：标题、说明、★特别提示★、当事人信息、诉讼请求和依据、约定管辖和诉讼保全、事实和理由、具状人落款；文末附候选稿免责声明。纯标准库生成，无需安装 python-docx。

### 模板来源与格式

格式依据最高人民法院、司法部、中华全国律师协会法〔2024〕46号《部分案件民事起诉状、答辩状示范文本（试行）》共 11 类：`assets/templates/official_templates.json` 完整收录民间借贷、金融借款、买卖、离婚、劳动 5 类的要素行，其余案由走通用骨架（同样的官方章节顺序）。

模板用静态 JSON 而不是数据库：官方要素行是固定文本，本 skill 不存储用户案件、不需要并发查询或事务；JSON 随 skill 分发、随 Git 版本管理，打开即可修改。新增案由只需在 `case_types` 下加一份配置，结构相近的用 `extends` 复用。

勾选项在要素未提供时保留 `□`，命中时打 `√`；未提供的字段留空，不填"常见值"。

### 单独运行演示

```bash
# 合格样例 → PASS
python3 scripts/validator.py --input examples/sample_valid.json \
  --report /tmp/report.md --json /tmp/report.json

# 问题样例 → BLOCKED，含 10 项 ERROR
python3 scripts/validator.py --input examples/sample_invalid.json \
  --report /tmp/report.md --json /tmp/report.json --lpr 3.45   # 3.45 表示 3.45%
```

不需要安装任何第三方依赖，Python 3.10+ 即可。

完整的端到端演示（原始起诉状 → Agent 抽取 → 门禁报告 → 要素式起诉状 docx）见 `examples/demo/README.md`，含合格与问题两个真实案例。

## 输出

- `report.md`：人读报告，按 ERROR / WARNING / INFO 分组，含字段路径与处理建议。
- `report.json`：机读结果，含 `decision`、`error_count`、`warning_count`、逐条 issue。
- `要素式起诉状.docx`：门禁通过后按最高法示范文本格式生成的表格化候选文书（仅此步产出文书）。

## 边界与免责声明

本 skill **只做机械校验**，不构成法律意见：

- 校验通过 ≠ 诉讼请求成立、证据充分、符合特定法院立案要求。
- 利率上限校验只做数值比较，是否适用四倍 LPR 由律师判断。
- 诉讼时效只提示"超过 3 年"，不认定中断、中止。
- 所有输出均为候选文书，必须由律师或当事人逐项复核。

## License

MIT
