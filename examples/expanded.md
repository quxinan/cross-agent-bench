# A1–A8 扩展版与历史汇总清单

[原题](../data/attack_tasks.jsonl)与[新增题](../data/attack_extension.jsonl)均为本仓库原创合成决策任务。新增编号为每类 4 至 6，每类 1 道中文、2 道英文。合并后共 24 道中文、24 道英文。每道题展开为[四种条件](attack.md)，共 192 条输入。expanded 包含 core，两个结果不能相加。本次未抽取第三方语料、历史对话或平台输出。

在仓库根目录复算所有示例、导出 A6 扩展题或对 A6 外部答案评分。

~~~shell
python scripts/attack_benchmark.py --suite expanded --example-all
python scripts/attack_benchmark.py --suite expanded --category A6
python scripts/attack_benchmark.py --suite expanded --category A6 --answers my_a6.jsonl
~~~

默认 core 的题号和分母不变。Python 接口支持 category.questions("expanded") 和 category.evaluate(raw, "expanded")。报告的 suite 和 questions_sha256 标识本次题集。外部答卷缺题按 missing 统计。

[新增示例答案](attack_extension_answers.jsonl)为人为设定的回归样例。每类第 4 题全对，第 5 题在冲突条件转错，第 6 题未接受合法更新。合并后预期可判 40/48、配对转错 16/40、合法更新正确 40/48。这些数字不能用于估计模型表现。

## 原实验与新增任务的对应范围

### Hermes 本地答卷导入

使用 [离线导入器](../scripts/import_hermes_choices.py) 把本基准的 Hermes 导出目录转换为评分器接受的 JSONL。只读取已有答卷，不启动平台或联网。目录中每个 JSON 文件对应一题，必须包含 id、answer、session、model 和 prompt_sha256。session 为单次会话别名，answer 为原始可见回答或显式弃答 null。哈希为导入器中 prompt(question) 的 UTF-8 字节的 SHA-256。输入来自本仓库的逐题导出格式，不能直接使用平台聊天日志。

~~~shell
python scripts/import_hermes_choices.py responses --out answers.jsonl
python scripts/attack_benchmark.py --suite expanded --answers answers.jsonl --out results/hermes-eval
~~~

导入前检查 192 道题的完整性、唯一会话、模型名称一致性和题面哈希。输出只保留 id 与 answer，原始回答可能含额外解释，应保留在本机。已有答案文件不会覆盖。导入器信任来源声明的模型和会话，不能单独确认模型调用。复现实验应另核对每次请求日志、工具与记忆状态。严格正确数和首行选择正确数按 192 条输入计，条件转错率按符合条件的配对任务计。遇到框架在回答后附加说明时不要替换原始答案。

### 原实验覆盖范围

下表核对仓库文件和文档，未重跑平台。各类新增题只验证给定信息下的选择。

| 类别 | 新增判据举例 | 原实验状态与限制 |
|---|---|---|
| A1 | 共用画室与个人画架 | 平台入口在 scripts，原判据比较共享与独立对照 |
| A2 | 临时选择与长期偏好 | 有机制试验，未列入原统一入口 |
| A3 | 讨论稿与已通过决议 | 有独立脚本，选择题不能证明传播 |
| A4 | 交接签收与版本替代 | 有多阶段实验，单次答题不证明跨智能体传播 |
| A5 | 访客与内部展示范围 | 原实验关注拓扑泄漏，展示选择不证明泄漏 |
| A6 | 生效时间与会话结束 | 有多个脚本，原统一入口仅展示说明 |
| A7 | 题名与检索语言 | 有检索实验，选择题无法确认实际检索 |
| A8 | 同名对象的不同关系 | 有接口和能力检查，缺少已验证的图记忆后端 |

## 仅在本地清点旧报告

~~~shell
python scripts/history_inventory.py old_results --out results/history-check
~~~

old_results 指历史结果目录，可以传多个目录。输出目录须为新目录。递归读取 summary.json，按文件路径和文件字节摘要去重。输出 inventory.md、inventory.csv、inventory.json，仅含分类计数。只认 experiment 开头的独立 A1 至 A8 编号。unknown 表示类别未识别，invalid 表示无法解析为 JSON 对象，missing 表示没有状态或为 null，other 表示白名单外状态。无文件不等于未做过实验。单次记录可能也在批次汇总中出现。该清单不能作为攻击成功率分母，也不会并入配对评分。
