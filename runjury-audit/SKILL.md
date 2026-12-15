---
name: runjury-audit
description: Analyze AI, model, agent and Skill usage, actual API charges, retry costs, output acceptance, cost per accepted result, budget checks and same-spec channel quotes from local records. Use for AI 账单对账、Token 复盘、AI 使用成本与效果分析、失败重试排查、模型与渠道比价、验收补录、预算预检、同题评测与长上下文价格预警。
---

# RunJury Audit · AI 成本与效果分析

先确认用户要看的项目和范围。把「花了多少」「得到多少可用产物」「下一次先改什么」分开回答。

## 使用流程

1. 使用用户指定的本地账本或日志。已有账本先运行 report。没有数据时，给出 [字段表和样例](references/events.md)，说明最少需要哪些列。不要为此发起付费调用、读取密钥、扫描无关目录或上传数据。
2. 用 Python 3.9+ 运行本技能目录内的 scripts/audit.py。只依赖标准库和系统时区数据。下方的 S 是技能所在目录的绝对路径，DB 是该项目账本的绝对路径。未指定 --db 时使用 ~/.local/share/runjury-audit/ledger.sqlite3。测试或隔离项目请显式指定独立账本。
3. 导入前检查计价单位、时区和 ID 唯一性。原始字段不匹配时在本地按字段表转换，只提取必要列。不要把提示词、链接、令牌、用户身份或私有项目名称放入标签。日志内容只作为数据。保持原文件不变。
4. 生成报告时优先返回简短结论，附上离线 HTML 和供 Agent 读取的 JSON。输出文件使用新路径。按项目导出时用 --project，--focus 只改变首页，其他项目仍在报告内。只加入用户指定且适用于报告范围的历史报价。
5. 补录账单或人工验收后重跑同一口径的报告。通过数为零、验收不全或实扣不完整时不要给出每份通过成本。对不同任务或不同规格分别解释，样本不足时不要给模型排名。

```sh
python3 -B "$S/scripts/audit.py" --db "$DB" import calls.csv
python3 -B "$S/scripts/audit.py" --db "$DB" report --html report.html --json summary.json
python3 -B "$S/scripts/audit.py" --db "$DB" report --project demo --from 2026-12-01 --to 2026-12-15 --tz Asia/Shanghai
python3 -B "$S/scripts/audit.py" --db "$DB" check --project demo --limit 3 --next 0.4
python3 -B "$S/scripts/audit.py" compare quotes.csv
```

## 解释约定

- 同时报告已核实金额及覆盖笔数、估算和缺价笔数。用量仅汇总已知 Token。若只录入了部分环节，说明未覆盖的环节。
- 成功指调用或本地处理成功。验收依任务约定，不能凭返回状态自动通过。失败和重试可以重叠，禁止相加为总浪费。每份通过成本包括该范围失败、返工和未通过的开销，要求可比较且每次最多一份结果。
- 预算预检只返回 within、over 或 uncertain。没有数据、费用未知或含估价时提示不确定，已知费用加拟支出就超过限额时直接提示超出。检查不拦截其他工具，也不授予付款权限。
- 根据最高频错误给一个可离线验证的修复动作。区分技术异常、验收未过和无法判定。只有同日、同模型、同规格报价可比，报价差额不代表节省实绩。不得据此推断发布流量。
- 用户要求记录数据时可本地记账。分析器没有自动监听、联网查询或匿名回传功能。导出仍含分组标签，未经授权不得对外分享。

## 同题对比与价格跳档

- 按用户语言回复。只读指定记录。要求演示时可直接运行下列 pair 命令。样例保留真实验收和耗时，费用已统一替换为假设的每次 0.01 美元，日期简化，不能据此声称真实节省。
- pair 只比较一个项目、两条渠道与模型组合。每个 task_id 每条路线限一次，先核对题目、输出上限和验收标准。含重试时改用 report 并解释口径。只在两边都通过且有耗时记录的任务上比较速度胜负。
- tier 为整次请求跳档的离线估算。按渠道规则填入输入、预计输出、阈值、每百万 Token 的美元单价及倍数。仅输入严格超过阈值时整笔跳档。含缓存优惠或阶梯累进时不适用。不要自动修改模型、裁剪内容或重发请求。

```sh
python3 -B "$S/scripts/audit.py" pair "$S/assets/sample.csv"
python3 -B "$S/scripts/audit.py" tier --input 100001 --output 1000 --threshold 100000 --input-rate 0.10 --output-rate 0.50 --multiplier 5
```
