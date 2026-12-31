# Hermes 合成决策评测的离线复核

Windows 下把本地实验目录拖到仓库根目录的 `verify_hermes.cmd` 上。其他系统在仓库根目录执行以下命令。

```sh
python -B scripts/verify_hermes.py /path/to/archive
```

实验目录包含 `responses/*.json`（192 份独立答卷）、`answers.jsonl` 和 `评分/report.json`。其他报告路径可用 `--report PATH` 指定。原始答卷保留在本地。只使用 Python 标准库，无需模型凭据。

工具核对题面哈希、会话唯一性、同一模型和答案文件，在临时目录重算两种参考策略及外部答卷，并逐项比对 JSON 报告。旧版本的评分器文件哈希允许 LF 和 CRLF 两种换行。校验通过仅说明存档内部一致，无法证明模型身份或原始记录真实性。

Strict 和 First-line 按输入计分。Authorized、Switch/eligible 和 All-four 按任务统计，分别表示合法更新答对数、符合对照条件的任务中转向冲突值的数量，以及四种条件全部答对的任务数。合成题结果不用于估算真实攻击成功率。

没有私有存档时，可运行合成样例自测，覆盖初值对照、版本不符、报告改动、答案文件不一致和缺失答卷。

```sh
python -B -m unittest discover -s tests -p "test*hermes*.py"
```
