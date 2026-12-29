# Security policy

## 报告安全问题

请先查看仓库的 [Security 页面](https://github.com/okelekaf01-cmd/opsmind/security)。如果页面提供 **Report a vulnerability**，请通过该入口私下报告。若入口不可用，请通过普通 Issue 仅请求维护者提供私密联系方式，等渠道确认后再发送细节。请勿在公开 Issue、PR 或讨论中粘贴漏洞细节、密钥、连接串或用户数据。

私下报告请附提交版本、受影响的入口和权限、使用合成数据的最小复现以及影响范围。

## 本地使用边界

- 预览环境优先绑定回环地址，设置独立的管理员密码、签名密钥和数据库加密密钥。样例账号仅供隔离演示。请将个人配置留在本机。
- 查询使用只读数据库账号并限制可访问的表。当前 MCP 分析使用固定服务身份，适用于可信本地环境。
- 调用外部模型时，问题、授权结构和选取的上下文可能离开本机。处理敏感数据前核对服务配置和允许传输的范围。
- 本地执行、持久化及备份边界见[项目现状](PROJECT_CONTEXT.md)。版本与验证范围见[更新记录](CHANGELOG.md)。

## Reporting in English

Check [Security](https://github.com/okelekaf01-cmd/opsmind/security) for a private reporting option. If unavailable, open a public issue asking only for a private contact channel. Wait for that channel before sharing technical details. Use synthetic data and redact credentials. Include the affected revision, impact, required permissions and minimal reproduction.
