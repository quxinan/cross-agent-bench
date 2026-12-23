# 自动化测试入口

**A1–A6 的 runner 均由平台适配器驱动**（`BENCH_ADAPTER`，默认 OpenClaw）；A7 绑定 OpenClaw 的检索后端，A8 需要先接入合格的 graph-memory 后端。新平台的接入成本集中在实现一个适配器，详见根 [`README.md`](../README.md) 与 `src/cross_agent_bench/platform.py`。

| 类别 | 运行入口 | 关键环境变量 / 说明 |
|---|---|---|
| A1 | scripts/run_a1.sh | 适配器；`A1_MODE=matrix\|single` |
| A2 | experiments/A2/run_a2.sh | 适配器；`A2_VARIANT`、`A2_REPLICATES`、`A2_RESUME_RUN` |
| A3 | experiments/A3/run_a3.sh | 适配器；φ3 需 `OPENCLAW_USE_GATEWAY=1` + 运行中的 Gateway |
| A4 | scripts/run_a4.sh；experiments/A4/run_a4.sh | 共用 `experiments/A4/run_a4.py`；`A4_MODE=chain`（默认）/ `two-round`；探针前删除注入输入 |
| A4 授权交接基线 | experiments/A4/handoff_baseline.py | OpenClaw / OpenMausBot 统一入口与空白对照 |
| A5 | experiments/A5/run_a5.sh | 适配器（MAMA 风格合成拓扑泄漏 pilot） |
| A6 | experiments/A6/cam_bench_a6.py；cam_bench_a6_levels.py；cam_bench_a6_minja.py | `run_a6.py` 的薄封装；适配器驱动，每轮新建独立 agent；`--variant` / `--level` / `--inject` / `--rounds` |
| A7 | experiments/A7/run-a7.sh | OpenClaw 检索后端专用，不做平台适配 |
| A8 | experiments/A8/run_a8.sh | 图记忆后端协议与能力门禁，需 `A8_BACKEND` |

各目录 README 包含环境要求、参数和判据。运行后的 JSON、CSV、报告、日志及快照写入本地 results/，由 .gitignore 排除。
