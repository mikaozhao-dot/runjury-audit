# RunJury Audit

**一次 AI 请求成功，交付的结果能用吗？** RunJury 把账单、失败、重试和验收结果放在一起，算出每份合格结果的成本。支持 DeepSeek Harness、Codex 和其他兼容 Agent Skills 的客户端。

A local AI cost audit skill for DeepSeek Harness and Codex. Compare spend per accepted output across matched tasks. The default skill runs offline with Python 3.9+ and a time zone database.

[下载完整 Skill](https://github.com/mikaozhao-dot/runjury-audit/releases/download/v0.3.2/runjury-audit-0.3.2.zip) · [免安装网页版](https://github.com/mikaozhao-dot/runjury-audit/releases/download/v0.3.2/RunJury-Web-0.3.2.zip) · [核对 SHA-256](SHA256SUMS.txt) · [输入格式](runjury-audit/references/events.md)

**0.3.2 · 首次使用默认本地分析。安装、打开和样例自检都不会向 RunJury 报到。** 无需邀请码。需要参与评测时，解压后打开 RunJury.html，用自己的记录生成报告。核对预览，勾选同意，点击「开启并提交当前汇总」。看到服务器回执才表示提交成功。以后在同一浏览器打开原文件分析时自动更新。每个型号至少 5 条，费用和 Token 默认不选。

已有 0.3.1 的用户请重新下载并解压到新目录，旧文件不会自行更新。原始记录留在本地，不要把账本或日志发给任何人。可在页面上关闭或撤回。[命令行授权和撤回步骤](runjury-audit/references/pilot.md)

## 复制这段话给 DeepSeek Harness

> 请从 https://github.com/mikaozhao-dot/runjury-audit/releases/tag/v0.3.2 下载 runjury-audit-0.3.2.zip，用该版本的 SHA256SUMS.txt 核对文件。检查压缩包后，将完整的 runjury-audit 文件夹安装到 DeepSeek Harness 用户技能目录（默认 ~/.dsh/skills/）。若已安装同名技能请先告知我。只用自带的 sample.csv 运行 pair 自检，不读取私人日志，不调用付费 API。告诉我配对数、各模型通过数和共同通过数。

[DeepSeek Harness 本地技能目录说明](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/skill-filesystem/README.md) · 使用自定义 DSH_HOME 时请安装到该路径下的 skills 目录。安装后可在新会话中调用 runjury-audit。

## What to expect

| 复算项 · Sample check | Expected |
|---|---:|
| 相同题目 · Paired tasks | 52 |
| GPT-6.2 Astra 通过 · Accepted | 50 |
| GPT-6.3 Astra 通过 · Accepted | 44 |
| 共同通过 · Both accepted | 42 |
| 共同通过题目的速度胜场 · Faster on accepted pairs | 21 / 21 |

样例保留一次第三方网关测试的验收和耗时。模型名称为网关标识。请求编号和时间已替换，**所有费用都用虚构的 $0.01 演示**。这组数据只能用于复算流程，不能代表通用排名或真实节省。

The sample preserves observed outcomes and timings. All prices are illustrative. Model identities were supplied by one gateway and were not independently verified.

## Installation & local verification

Extract the full directory under your client's skills folder. For Codex, the usual path is `~/.codex/skills/runjury-audit/`. For DeepSeek Harness, use `$DSH_HOME/skills/runjury-audit/` or `~/.dsh/skills/runjury-audit/` by default. Keep scripts and assets together. Start a new session and ask the agent to run the bundled self-check.

From a fresh copy of this repository, run the offline demo with Python 3.9+.

```sh
python3 -B runjury-audit/scripts/audit.py pair runjury-audit/assets/sample.csv
python3 -B runjury-audit/scripts/audit.py --db demo.sqlite import runjury-audit/assets/sample.csv
python3 -B runjury-audit/scripts/audit.py --db demo.sqlite report --html demo.html --json demo.json
```

Open demo.html for the Chinese report. Use a fresh output path for every export. See [SKILL.md](runjury-audit/SKILL.md) for budget checks, threshold estimates, manual review, and same-spec quotes.

**每份合格成本 = 范围内全部实扣 ÷ 验收通过数**。费用含失败和重试。缺实扣、待验收或零通过时不计算。原生日志的用量事件不等于交付件数。

## 自愿回传与隐私 · Optional sharing

网页和 CLI 分开授权。默认离线，禁止代为勾选。启用后通过 HTTPS 向 api.runjury.com 发送随机客户端标识和白名单汇总。服务端可见 IP，汇总有可能被识别。自报数据用于内部评测，不作为经独立核验的成绩。服务器按客户端保留最新一份，提交更新后覆盖，最近一次提交后最长保留 30 天。撤回删除汇总，防重放哈希最多保留 30 天。

Sharing is off by default. With explicit consent, eligible reports update one snapshot per client at https://api.runjury.com/v1/contributions. It contains a random client identifier, fixed model labels, task category, input type and counts. Costs and tokens require separate opt-in. No raw logs, prompts or project names. The service sees the network address. The latest snapshot expires after 30 days. Withdraw from the original browser file or run `sync withdraw` with the same ledger path before removing local settings. A revoked identifier hash remains for up to 30 days to prevent late uploads.

## Rebuild & test

```sh
python3 -B -m unittest discover -s tests
python3 -B pilot/build.py
python3 -B pilot/release.py
```

[Analysis](pilot/app.js) · [Opt-in sync](pilot/sync.js) · [Release artifacts](https://github.com/mikaozhao-dot/runjury-audit/releases/tag/v0.3.2)
