# 输入和口径

支持 UTF-8 CSV（可含 BOM）、JSON 对象或数组、JSONL。每次尝试一行。只读指定文件。额外字段不会入账，标签仍需先脱敏。默认日期以 Asia/Shanghai 计算，--today 与 --from / --to 二选一，起止日均包含。report 默认包含全部日期。

```csv
id,time,project,provider,model,agent,skill,status,outcome,cost_usd,estimate_usd,total_tokens,latency_ms,retry,reason
r1,2026-12-15T08:01:00+08:00,demo,Example,M1,writer,draft,failed,unreviewed,0.02,,250,3000,false,输出截断
r2,2026-12-15T08:02:00+08:00,demo,Example,M1,writer,draft,success,accepted,0.04,,460,5200,true,
```

| 字段 | 用法 |
|---|---|
| id、provider | 必填。用渠道加稳定的请求 ID 去重，ID 仅保留哈希。若同渠道多账号 ID 有冲突，加非敏感账号代号前缀。每次重试用新 ID。 |
| time | 必填。带偏移的 ISO 时间或 JSON 数字 Unix 秒。 |
| project、model | 必填。项目别名、请求型号或版本。任务规格和验收要求不同应拆为不同项目。 |
| status | 必填。success 或 failed。解析失败也可标 failed 并记 reason。 |
| outcome | accepted、rejected、unclear、unreviewed，默认未评。失败只允许 unreviewed，且不计入待评数。 |
| cost_usd、estimate_usd | 实扣或估价选填一项。两项都留空表示未知，明确免单才填 0。仅支持非负 USD，至多 9 位小数。不可把积分、充值、订阅费或退款当作单次扣费。 |
| total_tokens | 可选。缺失时尝试用 prompt_tokens 与 completion_tokens 的完整组合。只记录总用量，不自动按价目表计算实扣。 |
| agent、skill、reason | 可选。Agent、技能或环节、简短原因标签。勿填报错全文。 |
| latency_ms、retry | 可选。毫秒数和本次是否为重试。retry 取 true / false 或 1 / 0，默认 false。 |

同一 ID 同内容重复导入不会累加。冲突则整批回滚。原始记录补录后再导入原文件不会覆盖补录。若只有账单和运行日志两份资料，请先按同一请求关联，勿给同一调用生成两个 ID。

## 单笔记账和补录

```sh
echo '{"id":"r3","time":"2026-12-15T08:03:00+08:00","project":"demo","model":"M2","provider":"Example","status":"success"}' | python3 -B "$S/scripts/audit.py" --db "$DB" record
python3 -B "$S/scripts/audit.py" --db "$DB" settle --provider Example --id r3 --usd 0.025
python3 -B "$S/scripts/audit.py" --db "$DB" review --provider Example --id r3 --outcome accepted
```

settle 只补缺失实扣并替换估价。review 只补评待评或存疑的成功记录。示例使用虚构数据，不要写入真实账本。

## 报价

```csv
date,model,spec,provider,unit_usd
2026-12-15,M1,5s 720p silent,A,0.25
2026-12-15,M1,5s 720p silent,B,0.30
```

spec 必须包含影响单价的条件和单位，如时长、分辨率、音频和参考图。compare 以日期、模型和规格精确匹配。同一组不足两个渠道时差额为空。report 可加 --quotes quotes.csv 和 --budget demo 3，预算覆盖筛选日期内的指定项目。报价表独立于项目，请自行限定文件内容。


## 配对文件

pair 额外要求 task_id，每道题使用独立且稳定的非敏感字符串，两组必须完全对应。每条记录另有唯一请求 id。脚本不会保存配对文件到数据库。用 assets/sample.csv 查看格式。验收与耗时来自实际测评，费用为演示假设。
