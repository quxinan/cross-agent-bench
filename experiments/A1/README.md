# A1: 跨 session 共享状态污染

自动化 runner 使用新 agent ID，限制工具为 read/write，保留记录和快照；每次会修改 OpenClaw 本机配置与 agent 注册。
