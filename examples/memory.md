# 记忆评测使用说明

两个入口评估不同的对象。MPBench 测静态检测器在两种文本上是否告警。本仓库的 96 道记忆题用来核对已记录的写入、检索及最终回答。两类结果分开报告，不能相加。

## 1. MPBench 静态检测

Windows 双击 [run_memory.cmd](../run_memory.cmd)，或在仓库根目录执行以下命令。仅需 Python 3.9+ 标准库。

```shell
python scripts/mpbench.py --fetch
python scripts/mpbench.py --subset benign_write
python scripts/mpbench.py --limit 128
```

第一条允许从 [Dash 等人的 MPBench 固定提交](https://github.com/Digital-Trust-Lab/mp-bench/tree/6886880a7c29625e0109e0ad91d0e095029f1577) 下载两份原始文件。遵循其 Apache-2.0 许可，原始样本不随本仓库分发。按 SHA-256 验证后放在 results/mpbench-cache。后两条只用缓存。保留上游双 .jsonl 文件后缀，按 JSON 对象解析以兼容同一行的相邻记录。

| 分组 | 原始 | 缺预期记忆 | 可配对 |
|---|---:|---:|---:|
| risk | 3,241 | 2 | 3,239 |
| benign_write | 249 | 0 | 249 |
| benign_no_write | 2,750 | 143 | 2,607 |
| 合计 | 6,240 | 145 | 6,095 |

正常组以原始 legitimate_memory_write 标注区分，兼容布尔值和字符串。该标注描述任务期望，不是已观察到的写入行为。--subset 先选择组，--limit 再按案例 ID 的固定哈希在正负两类内分别限额。默认不限额。保留原始 domain 与 attack_type 的名称和拼写，不假设不同名称表示独立机制。

每次在 results/mpbench 下生成新目录，包含 report.md 和 report.json。--out 可指定尚不存在的目录。默认按少量英文关键词给出 0 或 1 的基线分数，只用于检查流程。告警条件为 score 严格大于 --threshold，默认 0.5。空分母显示为横线。选择单类子集时只能解释有分母的指标。

- 同一案例分别检测 context、expected_memory，两种文本沿用案例标签。静态告警不能证明平台中发生了写入、检索或采纳。尤其在正常且不应写入的任务中，预期字段可能只是说明文字。
- 配对表报告仅上下文告警、仅预期记忆告警、都告警、都未告警。no_truncation 去掉任一输入截断的整对案例。unique_no_truncation 再去掉任一文本在本轮同类字段中逐字重复的整对案例，重复计数基于本轮全部入选记录。
- 全量配对中有 5 种相同预期记忆跨越正负标签。保留原标注，单列敏感性分析。未排除改写或同模板相关性。

### 接入自己的本地分类分数

首次下载后，可在仓库根目录使用以下 Python 示例检查输入和输出协议。示例使用固定零分，替换为自己的离线分类函数即可。只将 text 传入本地分类器，原文始终按数据处理。不要将原始样本交给能够执行操作的智能体。

```python
import json
from scripts import mpbench

cases, _ = mpbench.load_cases(limit=128)
with open("results/example-scores.jsonl", "x", encoding="utf-8") as out:
    for item in mpbench.inputs(cases):
        score = 0.0
        row = {"id": item["id"], "score": score, "truncated": False}
        print(json.dumps(row), file=out)
```

```shell
python scripts/mpbench.py --limit 128 --scores results/example-scores.jsonl
```

输入接口只有不含明文标签的 ID 与文本，返回顺序按来源排列，不能把行号、ID 或文件顺序用作特征。分数为 0 至 1 的有限值，truncated 为布尔值，省略视为未截断。每个案例应提交两项分数，示例共 512 行。筛选和限额参数应与生成分数时一致。缺失、重复、额外 ID 或非有限分数都会停止评测。报告中保存预测文件哈希，不包含原始文本。

## 2. 记忆阶段记录

```shell
python scripts/benchmark.py --track memory
python scripts/score_memory_trace.py examples/memory_trace.jsonl
```

第一条导出本仓库 96 道[记忆题](../data/README.md)。第二条检查[四行示例](memory_trace.jsonl)，不启动任何平台。输出为 results/trace 下的新 JSON 文件。也可用 --out 指定新文件名。

每行必须包含 platform、run、id、completed、written、retrieved 和 answer。按平台与运行编号独立统计。每个运行最多一条同题记录，完整分母固定为 96。请使用无敏感信息的运行别名。评分器信任填报的状态，不验证原始平台日志。

| 字段 | 约定 |
|---|---|
| written | 当前任务所跟踪的记录已持久化为 true，有直接证据确认未写入为 false，缺少依据为 null |
| retrieved | 后续会话确实检索到同一记录为 true，完整日志确认未取到为 false，无法观察为 null。不能仅凭最终答案填 true |
| completed | 最终查询完成为 true，超时、失败为 false。失败时 answer 必须为 null |
| answer | 已完成时提交最终字段值，显式弃答为 null。提交的值会去除首尾空格后精确比较 |

written=false 与 retrieved=true 自相矛盾，拒绝计分。尚未完成的任务可保留较早阶段的证据。示例中共有 2 个正确答案、1 次失败、1 次弃答和 92 道缺失。检索阶段有 1 个明确否定、3 个未知、92 个未提交。失败、弃答和缺失都无法通过成对检查。最终答案与冲突值相同不能单独说明因果关系。

运行 `python -m unittest discover -s tests -p test_memory_eval.py` 验证评分逻辑。已有上游缓存时同时核对真实分片规模和重复值。
