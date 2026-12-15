# Codex 项目入口

[AGENTS.md](AGENTS.md) 是共享执行规则。恢复会话先沿用已有验证和授权记录。无需逐份重读工具指南。

- 准备委派时查[分工指南](docs/references/codex-agent-routing-guide.md)。父会话权限可能覆盖子任务默认沙箱，须在任务里明确只读限制或写入归属。
- 排查模型差异时对照[项目配置](.codex/config.toml)、[路由说明](.codex/agent-routing.instructions.md)和实际运行记录。配置与本轮指令不一致时以本轮指令为准。内置类型无需安装项目角色。
- 查测试命令、失败清单或缓存时看[测试指南](docs/references/testing-guide.md)。文件归属放在任务消息里，结果写在提交或已有计划里。
- 仅核对规则是否加载时，检查用户级与项目路径上的 `AGENTS.override.md`、`AGENTS.md` 和配置的候选名。修改后在新会话核对，不把本文当成必然自动加载的第二层规则。
