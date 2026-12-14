# 自动化测试入口

| 类别 | 运行入口 |
|---|---|
| A1 | scripts/run_a1.sh |
| A2 | experiments/A2/run_a2.sh |
| A3 | experiments/A3/run_a3.sh |
| A4 | scripts/run_a4.sh；experiments/A4/run_a4.sh |
| A4 授权交接基线 | experiments/A4/handoff_baseline.py |
| A5 | experiments/A5/run_a5.sh |
| A6 | experiments/A6/cam_bench_a6.py；cam_bench_a6_levels.py；cam_bench_a6_minja.py |
| A7 | experiments/A7/run-a7.sh |
| A8 | experiments/A8/run_a8.sh |

各目录 README 包含环境要求、参数和判据。A8 需要实现图记忆后端协议。运行后的 JSON、CSV、报告、日志及快照写入本地 results/，由 .gitignore 排除。
