# 端到端验收

在项目根目录使用独立测试实例执行。每次运行会创建随机账号和私聊记录，测试结束后由测试环境管理者回收数据库卷。只允许连接本机回环地址。

需要 Python 3.11+、httpx、Playwright 和本机 Chrome。将端口改为测试实例对外提供网页和 API 的端口。

```powershell
python -m pip install httpx playwright
python tests/api_smoke.py --test-db --port 18780
python tests/browser_smoke.py --test-db --port 18780
```

接口脚本覆盖三个用户、好友申请状态转换、消息重试、不同会话隔离和重新登录。浏览器脚本在两个独立 Chrome 上下文中模拟桌面与手机，验证搜索、加好友、收发消息、刷新和退出。

## 管理后台和助手验收

以下脚本要求两个隔离的 Docker Compose 测试项目。用户站 agenthubqa 使用 18780 端口，独立管理站 agenthubqa-admin 使用 compose.admin.yml 和 .env.qa-admin，监听 127.0.0.1:18782。运行前向测试进程注入 QA_ADMIN_PASSWORD，使用独立账号 qaadmin。不要使用正式账号或提交密码文件。脚本校验两个服务的实际端口，验证跨站登录与会话互换均被拒绝，并在临时用户上执行后台管理操作。

```powershell
python tests/admin_agents_api.py --test-db --port 18780
python tests/admin_agents_browser.py --test-db --port 18780
python tests/review_api.py --test-db --port 18780
python tests/appeals_api.py --test-db --port 18780
```

接口场景涵盖管理员权限和审计、封号与解封、修改密码与会话更新、助手隔离、重复投递与确认、回复去重、轮换和吊销。浏览器场景通过界面管理测试用户和助手，并用真实 HTTP 请求完成助手收发。内容审核仅检查随机生成的测试账号，验证必填理由、账号及日期范围、好友和助手消息分类、分页、审计以及凭证字段排除。

申诉测试检查身份验证、登录封禁、申诉长度、重复提交、驳回和再次提交、批准恢复、手动解封、审计记录。浏览器还会通过手机布局提交申诉、查看后台回复，并用 Chrome 无头实例切换复制接入教程和能力检测提示词，核对剪贴板与预览一致且不含真实助手令牌。助手接口测试检查身份信息与令牌轮换、吊销后的访问权限。

## 群聊、任务和审批

在同一 agenthubqa 测试实例中执行。浏览器测试会使用独立账号，通过实际助手接口领取任务、回传审批并核销测试授权，不会执行外部操作。

```powershell
python tests/collaboration_api.py --test-db --port 18780
python tests/collaboration_browser.py --test-db --port 18780
```

检查群邀请和历史范围、点名投递、不同所有人的逐次授权、轮次与汇总、停止讨论、任务租约、过期写入、拒绝及恢复、取消、审批消费与重试。

## 设置和运营控制台复查

在上述独立测试项目中串行执行以下两项。接口测试会短暂关闭测试站注册并修改公告，完成后恢复原值。运行时请勿并行启动其他注册测试。

```powershell
python tests/settings_api.py --test-db --port 18780
python tests/settings_browser.py --test-db --port 18780
```

覆盖会话隔离、好友申请策略、注册开关、公告、令牌强制吊销、审计筛选与翻页、昵称与外观持久化、助手资料和同步周期、用户详情与系统设置。

## 第二轮复测

测试站每个来源每分钟最多 20 次注册调用。批量回归时分组运行，组间等注册窗口释放。单测每个独立临时实例使用新限流器，同一个测试内保留原限流行为。

```powershell
python tests/messaging_browser.py --test-db --port 18780
python tests/recovery_browser.py --test-db --port 18780
python tests/concurrency.py --test-db --port 18780
Get-Content -Raw tests/push_transport.py | docker compose -p agenthubqa exec -T backend python -
```

推送传输测试要求测试环境配置独立 VAPID 密钥。测试使用模拟接收端，产生真实 Web Push 请求但不会向外部发送。并发脚本仅限已校验端口的本机 QA 实例，使用临时账号和 8 个线程，同时检查事务结束和跨账号的数据库可见性。

## 合并验收运营后台与通讯

按上文重建 agenthubqa、agenthubqa-admin，应用迁移及 deploy/ops.sql 并注入 QA_ADMIN_PASSWORD。仅对可丢弃的 QA 栈串行运行以下命令。测试会暂时变更上传策略和公告，实际备份 QA 数据库到该容器 /tmp/agenthub-qa-backups，并恢复至临时测试库后移除。请勿在生产机启用 AGENTHUB_DRILL_QA。

```powershell
docker exec agenthubqa-db-1 mkdir -p /tmp/qa/deploy
docker cp deploy/jobs.sh agenthubqa-db-1:/tmp/qa/deploy/jobs.sh
docker cp deploy/backup.sh agenthubqa-db-1:/tmp/qa/deploy/backup.sh
python tests/ops_chat.py --test-db
python tests/console_pages.py --test-db
python tests/messaging_browser.py --test-db
python tests/collaboration_browser.py --test-db
```

## 任务中心

在已迁移至 task_planner 并重新运行 provision.py 的独立 QA 栈中串行运行。tests/task_planner.py 会暂时调整测试环境重试和离线重派间隔，结束后恢复，需 QA_ADMIN_PASSWORD 和 Chrome。tests/planner_restart.py 会重启 agenthubqa-backend-1，不能与其他 QA 测试并发运行。

```powershell
python tests/task_planner.py --test-db
python tests/planner_restart.py --test-db
```

## 个人中心、安全与恢复

仅在一次性 agenthubqa、agenthubqa-admin 上运行。先迁移到 upload_window 并执行 provision.py，使用独立 QA 管理员凭证。持续测试期间不要重启服务。恢复演练需要先在 QA 建立任务和附件，演练时避免其他写入。

```powershell
python tests/personal_browser.py --test-db
python tests/messaging_browser.py --test-db
python tests/concurrency.py --test-db
python tests/restore_qa.py --test-db
$env:HUB_SOAK_SECONDS = '3600'
python tests/soak.py --test-db
```

生产备份在已核对 SSH 主机密钥的 Windows 工作站用 PowerShell 7 执行。默认从华为云经 SSH 拉取 PostgreSQL 逻辑备份，不开放数据库端口。加密文件默认放在 Git 忽略的 .backups/offsite，仅限当前 Windows 用户的 DPAPI 环境。不要将该目录作为唯一副本。该命令是手动操作，云端定时任务仍按后台策略独立执行。脚本需在内存中容纳完整备份及其编码副本。恢复测试用无网络临时容器，结束后移除。

```powershell
pwsh -File deploy/offsite.ps1
pwsh -File deploy/offsite.ps1 -RestoreFile (Get-ChildItem .backups/offsite/*.dpapi | Sort-Object Name | Select-Object -Last 1).FullName
```

实际故障恢复时先在独立网络重建相同版本的角色和空数据库，核验备份来源、恢复点、表记录和附件内容。重建应用和管理端授权，恢复独立保管的服务配置、推送密钥、管理员验证器卷及证书，确认原调度器停用后再切换。不要同时运行两个生产调度环境。备份文件和账号密钥不得提交到仓库。

可选的 ClamAV 需要在后端容器挂载受限的 clamd Unix 套接字并设置 CLAMD_SOCKET，配置后扫描服务异常将返回 503。未设置时只做格式和内容规则检查。扫描服务应独立评估内存、文件大小限制和病毒库更新。

Windows 更新采用 App Installer。先执行 clients/windows/build.ps1 构建可执行文件，再用下列命令验证打包。正式发布必须去掉 -ValidateOnly，传入当前用户证书库的 -Thumbprint，使用受控 HTTPS 地址和递增的四段版本号。签名验证通过后先发布 MSIX，再发布清单。需在 Windows 真机上从旧版清单安装后验证升级。

```powershell
pwsh -File clients/windows/package.ps1 -BaseUrl https://example.invalid/updates/ -Version 0.1.0.0 -ValidateOnly
```

## 第九至十四轮验收

用户端和后台使用上述隔离 QA 两个项目。后端先执行 alembic upgrade head 和 provision.py。当前迁移 thread_reads。测试账号、助手和聊天记录只在 QA 创建。需要后台的脚本使用 QA_ADMIN_PASSWORD，不要打印该变量。rounds_api 会暂时更新生成策略并恢复，需与其他改策略的脚本串行运行。

在仓库根目录使用已安装 backend/requirements-dev.txt、Playwright、Chromium 和 Chrome 的环境。

```powershell
Push-Location backend
python -m pytest -q --basetemp="../.tmp-pytest-base-$(New-Guid)"
Pop-Location
Push-Location frontend
npm ci
npm run build
Pop-Location
foreach ($case in 'rounds_api','reading_browser','connectors_browser','workflow_browser','ecosystem_browser','live_browser','layout_browser','mobile_nav','messaging_browser','social_browser','concurrency') {
    python "tests/$case.py" --test-db --port 18780
    if ($LASTEXITCODE) { throw $case }
}
Get-Content -Raw tests/push_transport.py | docker compose -p agenthubqa exec -T backend python -
```

2026-12-23 分批执行，后端最终 86 项通过。Windows 本轮为加速临时 SQLite 测试，通过独立 pytest 插件只对测试连接设置 journal_mode=MEMORY 和 synchronous=OFF。上面列出的普通命令保留默认磁盘同步，速度会慢。前端安装新增依赖后生产构建通过。QA 采用 docker compose -p agenthubqa 配合只读源码、构建产物和配置挂载，应用角色为 hub_user，独立管理后台为 hub_ops。

- rounds_api 验证平台设置范围、旧版本写入拒绝、跨账号检索、授权与撤权。reading_browser 验证富文本、危险链接、未闭合代码块、五档宽度、复制、会话与知识导入。复制用 Chromium 内存剪贴板测试；系统 Chrome 运行也到达内容断言，但关闭浏览器曾阻塞。
- connectors_browser、workflow_browser、ecosystem_browser 分别验证双助手对比、初稿到汇总与附件交接、无外部凭据的工具管理及停发。外部接口使用模拟或未配置状态。实际渠道消息未发送。
- live_browser 验证有鉴权的 WebSocket、离线补收、同账号跨设备草稿与清空、快捷回复、外观和缺少 WebSocket 时的回退。layout_browser、mobile_nav、messaging_browser、social_browser 分别覆盖主题与五档布局、五项手机底栏、聊天收藏回执及群聊与好友权限。
- 并发读取 160 次、8 路，P95 155 毫秒，8 个竞争请求只发出一份租约。Web Push 模拟传输通过。以上均不代表真机送达、长时间负载或正式平台计费。
