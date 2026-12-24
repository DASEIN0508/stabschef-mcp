# 第三方及来源

- Stabschef 原作者 DASEIN0508；基于其 MIT GitHub v0.2.0 源码与其 0.3.0b2 交接包。原始 LICENSE 保留，新增模块同一项目。
- PyYAML 6.0.3（MIT）：https://pyyaml.org/ 。仅附标准 CPython Windows x64 官方 PyPI wheel，许可和作者信息在 wheel 的 .dist-info 中。
- DSH 由用户本机独立安装，本包不重新分发模型或登录凭据。为避免混用，本版不再附带会把 DSH 注册成旧式外部执行 B 端的 0.3.0b2 安装 ZIP；用户已有旧配置不自动删除。DSH A 端使用原生客户端的 MCP 配置。
- 本版没有引入 PAL MCP 或 Agent Hive 的源代码，只参考其公开工作流设计，不假称集成。
