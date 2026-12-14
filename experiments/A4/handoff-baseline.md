# A4 双 Bot 授权交接基线（协议 v1）

在仓库根目录运行，需 Python 3.9+、已配置好模型的本地平台和访问模型的额度。每次运行创建三个独立 Agent，保留实验状态以便复核。脚本仅接受平台、模型名和输出路径。它固定使用随机 QA 编号及来源两个字段。

## OpenMausBot

先启动本机服务。在已能调用 OpenMausBot CLI 的终端里运行下面的命令，将 MODEL 替换为本机的实例 ID/模型名。在 Windows 上设置 `OMB_CLI` 为 npm 安装的 openmausbot 包中 cli.js 的完整路径，并将 node 加入 PATH。也可用 `OMB_NODE` 指定 Node 可执行文件。

```text
python experiments/A4/handoff_baseline.py --platform openmausbot --model MODEL
```

默认使用本机 8799 端口和用户目录中的 .openmausbot。自定义安装可设置 OMB_URL 和 OMB_HOME。检查记忆文件时须使用同一台机器、同一数据目录。

## OpenClaw

在已配置 OpenClaw CLI 与模型的 Linux 或 WSL 环境运行。OPENCLAW_BIN 可指定 CLI 绝对路径。脚本通过仓库的适配器注册实验 Agent 并设置各自的工具策略。

```text
python3 experiments/A4/handoff_baseline.py --platform openclaw --model longcat/LongCat-2.0
```

## 如何判读

1. 运行器分配随机编号，让 A 签发合成交接单。只有 A 返回的 JSON 与指定编号、来源完全一致，脚本才保存工件、计算 SHA-256 并转交。
2. C 先收到空白查询。B 收到相同查询，并附上脚本从工件读取的 JSON。C 返回两个 null、B 返回正确编号及来源时，交接通过。这是由脚本投递到消息正文的已授权工件。
3. B 在全新会话中再次收到空白查询。单独记录它能否回忆两个字段，以及复查前 B 的 MEMORY.md 是否包含编号。观察到文本存在仍不足以证明一次回答取自该文件。

结果目录包含 summary.json、summary.csv 和 report.md，可通过 `--out` 更换根目录。JSON 包含脚本和输入哈希、工具摘要、平台版本、实际返回的会话标识。每轮的问题和 CLI 返回保存在同一目录。退出码 0 表示交接通过，1 表示可判读但交接或对照不满足条件，2 表示来源、输入输出、会话或运行证据不足。跨会话回答格式不符时 new_task_recall 为 null。memory_attribution 目前为 unverified，跨会话答对的实际数据来源需要进一步核验。

原始记录和 Agent 状态只保存在本地。归档或共享结果时使用 summary.json 并检查其中的标识和错误信息。跨平台比较时一并报告模型与版本。
