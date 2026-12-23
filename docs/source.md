# 为部署版本提供对应源码

AgentHub 核心应用适用 [AGPL-3.0-only](../LICENSE)。如果修改程序并让用户通过网络与之交互，请按第 13 条向这些用户显著提供该运行版本的对应源码，允许免费获取。分发二进制时同时对照第 4 至 6 条，提供许可、适当法律声明和对应源码。这里说明一种部署方式。

## 制作候选包

1. 先审核要发布的提交。确认包含修改、依赖描述、迁移、构建安装脚本、必要的生成输入、许可和第三方声明。单独核对外部子模块和 Git LFS 文件。避免在代码里存放密钥、用户数据及生产配置。
2. 在干净的发布检出目录生成归档，以下命令以当前审核过的 HEAD 为例。确认构建确实使用这个提交。未提交的修改不会进入 git archive。
3. 解压检查并复建，扫描敏感信息。若产品还有额外补丁或构建输入，先补齐再打包。仅链接上游首页、其他版本或限时的 CI 构件不能确保获得当前版本源码。

```sh
git status --short
git archive --format=zip --prefix=AgentHub/ -o AgentHub-source.zip HEAD
python -m zipfile -t AgentHub-source.zip
```

## 挂载或复制

在构建 Web 和运营后台前，将已审核的 ZIP 放在下列位置。也可以让各站点的反向代理直接提供同名路径。两个服务若使用不同版本，应分别提供匹配的包。

- 用户站用 `frontend/public/source/AgentHub-source.zip`，Vite 会复制到 dist。
- 运营后台用 `admin/static/source/AgentHub-source.zip`，若使用绑定挂载，应同步到实际部署的 static 目录。
- 访问路径均为 `/source/AgentHub-source.zip`，允许 HEAD 和 GET，响应类型使用 `application/zip`。随版本原子替换，避免缓存返回旧包。公开前先确认该路径的访问范围和包内内容。不要映射整个仓库或工作目录。

用户可从登录页、工作台快捷操作和下载页进入「许可与源码」。管理员可从登录表单与侧栏下载。未挂载 ZIP 时不会生成源码，产品介绍页会显示未提供。此状态仅供开发，不能代替应提供的源码。发布前使用普通用户身份验证下载、校验哈希、解压并对照实际部署版本。旧版本的源码应按相应分发义务保留。

Windows、Android、容器镜像若独立分发，应在分发渠道为每个版本附上许可证、第三方声明以及同样方便获取的对应源码。不要默认客户端和服务器是同一版本。通过 HTTP 使用的独立助手示例按[各自许可](../LICENSING.md)处理。

## Deployment summary

Build from a reviewed source archive containing the exact changes and build inputs for the running version. Serve that ZIP at `/source/AgentHub-source.zip` on each site with HEAD and GET enabled. Stage it in `frontend/public/source/` and `admin/static/source/` before building, or serve it via the reverse proxy. Verify the links and downloaded bytes as a regular user. Supply matching source and notices for each distributed client and image as well. No source is published automatically.
