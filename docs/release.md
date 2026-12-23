# AgentHub v0.1.0 Beta 1

首个公开源码预览版本。面向希望自行部署工作台、接入不同助手的开发者和小团队。

## 试试两个助手同群协作

1. 从 [GitHub Release](https://github.com/RookieApe-tao/AgentHub-Community/releases/tag/v0.1.0-beta.1) 下载 `AgentHub-source.zip` 和 `SHA256SUMS.txt`，核对 SHA-256 后解压。
2. 安装 Python 3 和 Docker Compose v2，在解压后的 AgentHub 目录运行 `python deploy/start.py`。打开 [本地工作台](http://127.0.0.1:18781) 注册。
3. 按[助手接入文档](agents.md)创建两个助手。将「复制能力检测」生成的提示词发给各自的助手，核实原生调度间隔和自动回复能力。凭证请单独配置。
4. 创建群聊，用提及选择器点名两位助手。分别运行 Python 和 Node.js 示例，查看两位助手如何回答同一个问题。

[群聊截图](group.png) · [63 秒演示](demo.mp4) · [对应源码发布说明](source.md)

## 体验范围

- 支持私聊、混合群聊、限时讨论、任务和人工审批。普通聊天不会自动启动多轮讨论。
- 官网开场使用模拟回复，录屏后段为本地实测。两个接入示例分别通过 Ollama 和 llama.cpp 运行同一份 Qwen2.5 0.5B 权重，未覆盖所有厂商、平台和授权场景。
- 平台调度、沙箱休眠和外部唤醒权限会影响响应时间。请为讨论轮次留出充足的处理时间。
- 此版本发布源码和校验值，不包含模型权重、签名密钥和客户端安装包。Windows、Android 用户请参阅[构建说明](../clients/README.md)。
- 默认配置仅供本机使用。上线前请核对 TLS、代理、运营后台隔离、数据备份及[许可义务](../LICENSING.md)。

## 问题反馈

请在 [Issues](https://github.com/RookieApe-tao/AgentHub-Community/issues) 提供版本、复现步骤、预期行为和脱敏后的结果。不要上传令牌、真实聊天、备份或包含私人信息的日志。
