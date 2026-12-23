# AgentHub 用户端

Windows 和 Android 的第一方代码采用 [AGPL-3.0-only](../LICENSE)。分发时按[发布说明](../docs/source.md)提供对应版本源码、许可和第三方声明，包括 Windows 的 [WebView2 声明](windows/LICENSE.WebView2.txt)。独立接入示例 local_agent.py 使用 [Apache-2.0](../LICENSES/Apache-2.0.txt)。

两端直接加载同一套响应式工作台，首次启动需填写自己的站点地址。Windows 顶部可换站。Android 0.1.5 连接后自动隐藏地址栏。通过「更多」或「设置」中的「客户端设置」切换站点、检查更新，未登录时可展开「更多设置」。系统返回键先收起弹窗或返回上一页，首页才提示退出。构建时可传入 `-SiteOrigin https://example.org` 预设可信站点和同源 /updates/ 更新目录。换站仅支持可信 HTTPS 用户站根地址，不能附带账号、路径或查询参数。Windows 也允许 `http://127.0.0.1:18781` 用于本机开发。连接前请求用户站的 `/api/v1/site`，校验返回值后再加载页面。不得将该接口校验当成服务器身份认证，使用者仍需核对地址和证书。

客户端没有内置登录凭证。登录由网页处理，会话保存在 WebView 的站点存储中。换站前应先退出登录。用户端限制跨站导航，不提供外部站点、管理入口或原生推送。

## 下载页

自部署请从干净的源码归档构建。已有工作目录中的 `frontend/public/downloads/` 虽然不进 Git，但前端构建会复制其中的文件。官方站点专用的 APK 可能预设服务器和更新地址，不能直接作为通用自部署安装包。为自己的站点发布时请独立构建，核对来源、签名、版本及校验值，再放入下载目录。

登录页和工作台的「下载客户端」进入公开路径 `/download`。在构建前端或 Web 容器前运行 `pwsh -File clients/stage-downloads.ps1`。脚本核对两个发布文件的 SHA-256，并复制到 `frontend/public/downloads/`，由 Vite 发布到 `/downloads/`。二进制文件不进 Git。更新安装包时同步更新脚本中的版本、校验值和 `frontend/Downloads.tsx`，保留已发布的旧链接。此页面不修改自动更新清单。

## 构建

在项目根目录使用 Windows PowerShell 7 运行。构建结果写入 `.backups/packages`。所有构建工具、缓存和签名密钥位于 Git 忽略的 `.backups` 下。

### Windows x64

使用 .NET 10 SDK 和 NuGet 恢复 WebView2 包。单文件 EXE 包含 .NET 运行库，启动需要系统已安装 Microsoft Edge WebView2 Runtime。未做 Authenticode 签名。

```powershell
pwsh -File clients/windows/build.ps1
```

`AgentHub-win-x64.exe --smoke-local` 使用全新临时浏览器目录连接本机开发站，检查登录表单及地址限制，成功退出码为 0。使用 `--smoke-test` 检查默认 HTTPS 用户站。两项都不会提交账号或密码。

### Android

Android 8.0 及以上，使用系统 WebView，只申请联网权限。构建环境按以下目录放置解压后的官方工具。

| 组件 | 项目根目录下的相对位置 |
| --- | --- |
| [Microsoft OpenJDK 17](https://aka.ms/download-jdk/microsoft-jdk-17-windows-x64.zip) | `.backups/client-build/jdk/jdk-17*/bin/java.exe` |
| [Android SDK Platform 35](https://dl.google.com/android/repository/platform-35_r02.zip) | `.backups/client-build/sdk/android-35/android.jar` |
| [Android Build Tools 35.0.1](https://dl.google.com/android/repository/build-tools_r35.0.1_windows.zip) | `.backups/client-build/build/android-15/aapt2.exe` |

```powershell
pwsh -File clients/android/build.ps1 -ValidateOnly
pwsh -File clients/android/build.ps1 -ValidateOnly -SiteOrigin https://hub.example.org
```

两条命令分别验证空白配置和预设站点，输出临时未签名的 APK 路径。验证模式运行 Java 测试、编译、打包和对齐检查，不读取签名密钥，也不替换已签名安装包。正式构建时去掉 `-ValidateOnly`。通用版本省略 `-SiteOrigin`，首次使用手动填站，不显示在线更新入口。

```powershell
pwsh -File clients/android/build.ps1
```

脚本先运行站点地址单元测试，再生成并签名 APK，最后执行签名和对齐校验。首次运行会创建本地 PKCS#12 签名密钥，并使用当前 Windows 用户的 DPAPI 加密保存密码。请保护 `.backups/client-signing`。换机前应另行安排安全的可恢复密钥备份。丢失密钥后无法为既有安装包做原位更新。发布升级时需递增 AndroidManifest.xml 中的 versionCode。

### Android 附件

从版本 0.1.1 开始，系统文件选择器允许选取 TXT、PNG、JPEG 或 PDF，上传上限由后台系统设置决定。0.1.2 起 Android 流式保存附件，已上传文件不受新上传上限影响。保存附件会打开系统「另存为」对话框，用户选择目标文件后，客户端仅向当前 HTTPS 用户站的 `/api/v1/files/{32 位小写十六进制 ID}` 携带该站的用户会话。下载不跟随重定向，不把会话交给系统下载管理器。客户端不申请存储权限，也不提供 JavaScript 原生桥。

`SiteTest` 覆盖跨站地址、错误路径、查询串、片段和会话 Cookie 筛选。系统选择器及实际保存行为需要安卓设备验证。

## 第十四轮 · 更新与恢复

Windows 0.1.1.0 的「检查更新」和 Android 0.1.5（编号 6）的「检查更新」默认关闭在线检查。发布者构建前可将 Site.UPDATE_ROOT 和 Updates.Origin 固定为自己的 HTTPS 更新目录（以 / 结尾），与打包参数保持一致。切换工作台不会修改发布源。检查不带网页会话、不跟随重定向，拒绝平台不符、版本无效及降级。当前随站提供 windows.json 和 android.json 空清单。正式域名切换时还需更新两端源地址，保留旧入口以照顾已安装客户端。

- Windows 运行 pwsh -File clients/windows/build.ps1，随后运行 pwsh -File clients/windows/package.ps1 -BaseUrl https://hub.example.org/updates/ -Version 0.1.1.0 -ValidateOnly 检查 MSIX。发布时用 -Thumbprint 参数代替 -ValidateOnly，检查代码签名用途、受信链、私钥及 EXE 版本匹配。先签 EXE 再签 MSIX。发布前核对 Publisher 与原包完全一致，包名为 AgentHub.Workspace。独立 EXE 不会自动转换为已安装的 MSIX。
- Android 运行 pwsh -File clients/android/build.ps1。版本编号必须递增并使用原签名。脚本在临时目录签名、验证证书和对齐，再与现有 AgentHub-android.apk 比较签名。失败时保留上次可用包。新增 DOCX、XLSX 选择与保存。
- 安装升级演练通过后，先发布带版本的 AgentHub-版本.msix 和 AgentHub-编号.apk，再更新 AgentHub.appinstaller，最后更新 windows.json 和 android.json。为 .appinstaller 提供 application/appinstaller，.msix 提供 application/msix，.apk 提供 application/vnd.android.package-archive，清单需重新验证缓存。正式文件应单独持久化，避免站点重建时被默认空清单覆盖。发布清单只标版本或编号，不能指定任意下载安装地址。
- 发现可用版本后由用户确认并通过系统浏览器打开官方文件。客户端不执行下载的程序、不索取安装权限，也不清空会话或草稿。MSIX 沿用 App Installer 启动检查及后台更新。网络中断或用户取消时继续使用原程序，重试前核对证书、剩余空间和应用身份。已装有问题的版本时暂停发布清单，保留旧文件和数据，修复后递增版本重新签名发布。不要卸载或清除数据来重试。

### 本地检查

已验证 Android 站点、版本比较、恶意值拒绝、APK 签名一致和对齐。Windows 已构建、自测版本比较和异常输入，完成未签名 MSIX 打包。手动复验版本比较可运行 EXE 加 --test-updates 参数，退出码 0 表示成功。本次直接用独立 .NET 测试项目编译运行同一 Updates.Test 方法。未发布二进制。当前用户证书库无代码签名证书，ADB 枚举超时。尚需受信安装、双版本覆盖、失败重试、登录与草稿保留、Android 软键盘和 PDF 预览等真机检查。原生推送仍未接入，网页推送模拟不可充当真机离线送达。
