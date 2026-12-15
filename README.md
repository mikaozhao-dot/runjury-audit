# RunJury Audit

Find the cost of one accepted AI result. A free, local Python tool and agent skill for reconciling billed calls, checking budgets, and comparing models on identical tasks. No account, API key, telemetry or network access required.

[Website and examples](https://runjury.com/) · [中文说明](runjury-audit/SKILL.md) · [Input fields](runjury-audit/references/events.md)

## Try it with 52 matched tasks

Use Python 3.9+ with a time zone database. Run from this repository.

```sh
python3 runjury-audit/scripts/audit.py pair runjury-audit/assets/sample.csv
python3 runjury-audit/scripts/audit.py --db demo.sqlite import runjury-audit/assets/sample.csv
python3 runjury-audit/scripts/audit.py --db demo.sqlite report --html demo.html --json demo.json
```

Open demo.html locally. Choose a fresh output path for each report. The HTML report is currently in Chinese. The JSON uses English field names.

The sample retains observed pass/fail labels and end-to-end durations. It uses synthetic IDs, one placeholder timestamp and a **fictional $0.01 for every call**. The website also shows ratios computed from actual charges. The CSV reproduces pass counts and timing, not the private bill. Both models were tested via one third-party gateway. A gateway label does not verify the underlying model. This sample does not establish a universal ranking.

## Install as an agent skill

Copy the inner [runjury-audit](runjury-audit) folder into the skills directory for your client. For Codex on macOS or Linux, run from the repository root.

```sh
mkdir -p "$HOME/.codex/skills"
test ! -e "$HOME/.codex/skills/runjury-audit" && cp -R runjury-audit "$HOME/.codex/skills/"
```

Start a new chat and ask `$runjury-audit Compare the two routes in the bundled sample.csv. Use pair. Do not call any paid APIs.`

## Your own records

Import CSV, JSON, or JSONL. Provide a unique id, time with UTC offset, project, provider, model, status (success or failed), outcome (accepted, rejected, unclear or unreviewed) and cost_usd. Use a separate task_id for paired comparisons and match the same inputs, limits and rubric across both routes. Only label an output accepted after grading. Omit unknown charges. Use a separate DB for real work.

Accepted unit cost = all billed attempts / accepted outputs. Includes billed failures and retries. The result is unavailable with missing charges, pending reviews or zero acceptances. A budget check is advisory. Strip secrets and identifying labels before importing. Reports contain group names and amounts. Keep them private.

## Preflight a whole-request price increase

```sh
python3 runjury-audit/scripts/audit.py tier --input 100001 --output 1000 --threshold 100000 --input-rate 0.10 --output-rate 0.50 --multiplier 5
```

Rates are USD per million tokens. A prompt strictly above the threshold triggers the multiplier on both input and output. Supply the rate schedule for your route. The example omits cache discounts, batch pricing, taxes and fees.

## Verify

```sh
python3 -B -m unittest discover -s tests
```

RunJury Audit is independent of model providers. [HardFence](https://github.com/mikaozhao-dot/hardfence) offers complementary local tools for usage analysis and agent safeguards.
