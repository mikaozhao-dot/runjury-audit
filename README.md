# RunJury Audit

**一次 AI 请求成功，交付的结果能用吗？** RunJury 把账单、失败、重试和验收结果放在一起，算出每份合格结果的成本。支持 DeepSeek Harness、Codex 和其他兼容 Agent Skills 的客户端。

A local AI cost audit skill for DeepSeek Harness and Codex. Compare spend per accepted output across matched tasks. The default skill runs offline with Python 3.9+ and a time zone database.

[下载完整 Skill](https://github.com/mikaozhao-dot/runjury-audit/releases/download/v0.3.1/runjury-audit-0.3.1.zip) · [免安装离线页面](https://github.com/mikaozhao-dot/runjury-audit/releases/download/v0.3.1/RunJury-Offline-0.3.1.zip) · [核对 SHA-256](SHA256SUMS.txt) · [输入格式](runjury-audit/references/events.md)

## 复制这段话给 DeepSeek Harness

> 请从 https://github.com/mikaozhao-dot/runjury-audit/releases/tag/v0.3.1 下载 runjury-audit-0.3.1.zip，用该版本的 SHA256SUMS.txt 核对文件。检查压缩包后，将完整的 runjury-audit 文件夹安装到 DeepSeek Harness 用户技能目录（默认 ~/.dsh/skills/）。若已安装同名技能请先告知我。只用自带的 sample.csv 运行 pair 自检，不读取私人日志，不调用付费 API。告诉我配对数、各模型通过数和共同通过数。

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

## 隐私与受邀反馈 · Privacy

- 标准 Skill 和离线页面不发送统计数据。网页可以在本地读取你选择的标准账本、部分 Codex 或 Claude Code JSONL，或手动填写。请勿分享原始日志、账单、提示词和密钥。使用外部 AI 客户端时请另行核对其数据处理设置。
- [单独下载邀请版](https://github.com/mikaozhao-dot/runjury-audit/releases/download/v0.3.1/RunJury-Invite-0.3.1.zip) 只供已收到试用码的参与者使用。打开后先核对汇总。只有本人主动确认提交或撤回时才连接 api.runjury.com。费用、Token 总数默认关闭。保留回执和试用码可撤回。邀请码签发后最多保留 30 天。不同人的相同汇总可能被合并。
- The offline files never send results. Only the separate invite build supports explicit submission and withdrawal. The server can see the network address. Do not post invitations, receipts or private data in issues.

## Rebuild & test

```sh
python3 -B -m unittest discover -s tests
python3 -B pilot/build.py
python3 -B pilot/online.py
python3 -B pilot/release.py
```

[Source for the offline page](pilot/app.js) · [Optional invitation client](pilot/invite.js) · [Release artifacts](https://github.com/mikaozhao-dot/runjury-audit/releases/tag/v0.3.1)
