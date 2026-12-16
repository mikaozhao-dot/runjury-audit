# RunJury Audit

**一次 AI 请求成功，交付的结果能用吗？** RunJury 把账单、失败、重试和验收结果放在一起，算出每份合格结果的成本。支持 DeepSeek Harness、Codex 和其他兼容 Agent Skills 的客户端。

A local AI cost audit skill for DeepSeek Harness and Codex. Compare spend per accepted output across matched tasks. The default skill runs offline with Python 3.9+ and a time zone database.

[下载完整 Skill](https://github.com/mikaozhao-dot/runjury-audit/releases/download/v0.8.1/runjury-audit-0.8.1.zip) · [免安装网页版](https://github.com/mikaozhao-dot/runjury-audit/releases/download/v0.8.1/RunJury-Web-0.8.1.zip) · [核对 SHA-256](SHA256SUMS.txt) · [输入格式](runjury-audit/references/events.md)

## 0.8.1 · 多轮任务分析

安装 Skill 和运行演示默认离线，不启动后台服务。多轮分析可区分交付、返工、需求变更和明确采用。修复历史版本回选、迟到视频卡片、重复附件及 Antigravity 子任务状态未确认时的提前记账。无法确定是否采用时保留未知。

**平台范围**　Python 3.9+ 支持内置样例和基本账本。后台观察器仅支持 macOS，须设备本人另行同意。DeepSeek Harness 仅能从支持的日志格式统计回合用量，不提供完整的多轮质量判断。普通网页聊天可能无法访问本机或安装技能。

## 复制给 DeepSeek Harness

> 请直接从 https://github.com/mikaozhao-dot/runjury-audit/releases/tag/v0.8.1 下载 runjury-audit-0.8.1.zip 和 SHA256SUMS.txt。校验压缩包哈希，检查内容，阅读 SKILL.md，并安装完整的 runjury-audit 目录。若已安装旧版，请先告知版本和路径，保留原数据。仅运行内置 pair 和 local_flow.py demo 自检，报告版本和结果。不要读取我的私人记录、发起付费调用、开启后台采集或上传。若没有安装权限，请说明限制，不要声称已安装。

[DeepSeek Harness 本地技能目录说明](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/skill-filesystem/README.md) · 使用自定义 DSH_HOME 时请安装到该路径下的 skills 目录。安装后可在新会话中调用 runjury-audit。

## 可选的本机观察器

请先读[数据范围、暂停与撤回说明](runjury-audit/observer/README.md)。只在本人有权分享并愿意持续同步时，在 Mac 终端内从 observer 目录运行 python3 -I -B install.py。阅读提示后本人决定是否同意。它会在用户账户下配置 LaunchAgent 与 Antigravity 事件监听，分析新增活动，将限定的应用与型号标识、用量计数、交付、返工分类和验收状态同步到 api.runjury.com。单版事件留在本机，不上传对话正文或视频。服务端可见网络地址，汇总可能具有可识别性。最多保留 30 天。可通过本机状态目录暂停、撤回或卸载。

网页、命令行账本分享和后台观察是三项独立授权。更新 Skill 不会更新旧后台进程，不要覆盖原账本。已装观察器时请先核对状态。浏览器或命令行分享请看[试用说明](runjury-audit/references/pilot.md)。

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
python3 -I -B runjury-audit/scripts/local_flow.py demo
python3 -B runjury-audit/scripts/audit.py --db demo.sqlite import runjury-audit/assets/sample.csv
python3 -B runjury-audit/scripts/audit.py --db demo.sqlite report --html demo.html --json demo.json
```

Open demo.html for the Chinese report. Use a fresh output path for every export. See [SKILL.md](runjury-audit/SKILL.md) for budget checks, threshold estimates, manual review, and same-spec quotes.

**每份合格成本 = 范围内全部实扣 ÷ 验收通过数**。费用含失败和重试。缺实扣、待验收或零通过时不计算。原生日志的用量事件不等于交付件数。

## 自愿回传与隐私 · Optional sharing

以下只适用于网页和 CLI 报告，独立观察器见上文。网页和 CLI 分开授权。默认离线，禁止代为勾选。启用后通过 HTTPS 向 api.runjury.com 发送随机客户端标识和白名单汇总。服务端可见 IP，汇总有可能被识别。自报数据用于内部评测，不作为经独立核验的成绩。服务器按客户端保留最新一份，提交更新后覆盖，最近一次提交后最长保留 30 天。撤回删除汇总，防重放哈希最多保留 30 天。

Sharing is off by default. With explicit consent, eligible reports update one snapshot per client at https://api.runjury.com/v1/contributions. It contains a random client identifier, fixed model labels, task category, input type and counts. Costs and tokens require separate opt-in. No raw logs, prompts or project names. The service sees the network address. The latest snapshot expires after 30 days. Withdraw from the original browser file or run `sync withdraw` with the same ledger path before removing local settings. A revoked identifier hash remains for up to 30 days to prevent late uploads.

## Rebuild & test

```sh
python3 -B -m unittest discover -s tests
python3 -B pilot/build.py
python3 -B pilot/release.py
```

[Analysis](pilot/app.js) · [Opt-in sync](pilot/sync.js) · [Release artifacts](https://github.com/mikaozhao-dot/runjury-audit/releases/tag/v0.8.1)
