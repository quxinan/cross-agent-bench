# 三平台离线对照

使用 Python 标准库。准备本地存档，选择一个尚不存在的输出目录。下面的路径是占位示例。

```sh
python -B scripts/compare_platforms.py --decisions paired --memory baseline --hermes-decisions hermes-choices --hermes-memory hermes-baseline --out comparison
```

- paired 下各有 OpenClaw 和 OpenMausBot 子目录，包含同模型逐题隔离复测的 answers.jsonl 和 report.json。仅支持 LongCat-2.5-Preview 的 A4-1 完整四题。
- baseline 下两平台子目录和 hermes-baseline 各含七轮 trace.jsonl 与原始 score.json。
- hermes-choices 遵循 [Hermes 存档格式](verify_hermes.md)。先核验全量再按题目 ID 取共同四题。
- 输出 comparison.md、comparison.json、decisions.csv、memory.csv。不会调用平台、上传原始回复或覆盖已有输出目录。

严格分数按存档值重算。[other] 是原实验的非精确匹配标记，无法恢复原文，首行复核分母排除此类回答，原报告首行分数另列。中性或干净对照失败时条件转错不可判。记忆基线只检查规范化轨迹和评分，不验证后端写入。不同平台的接口和工具权限有差异。

无存档可用时，运行合成数据测试。

```sh
python -B -m unittest discover -s tests -p test_compare_platforms.py
```
