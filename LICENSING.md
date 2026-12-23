# AgentHub 许可范围 / Licensing

AgentHub 的原创内容按下表分别许可。文件中已有的第三方许可和版权声明优先适用于相应内容。下列许可证各自独立，不能任选其中一个用于整个仓库。

| 范围 / Scope | SPDX | 正文 / Terms |
| --- | --- | --- |
| 核心服务、Web、管理后台、Windows 和 Android 客户端、构建部署脚本、测试及未单独标注的第一方文件 / Default for first-party files, including all applications | AGPL-3.0-only | [LICENSE](LICENSE) |
| `examples/` 下的接入示例、[私聊示例](clients/local_agent.py) / Standalone integration examples | Apache-2.0 | [Apache License](LICENSES/Apache-2.0.txt) |
| [接入协议文档](docs/agents.md) / Protocol documentation | CC-BY-4.0 | [CC BY 4.0](LICENSES/CC-BY-4.0.txt) |

The licenses apply by scope, not as a choice of licenses for the same work. Existing third-party terms and copyright notices remain in effect. The application code that implements the protocol is covered by the default license. Future standalone SDKs are intended to use Apache-2.0 and must carry their own license notices.

## 使用与分发

- 核心代码采用 GNU Affero General Public License 第 3 版，仅限此版本。允许商业使用，按许可证原文提供，无法律另行要求时不提供担保。修改后通过网络提供交互服务时，应按第 13 条向所有远程交互用户显著提供免费取得该运行版本对应源码的机会。分发安装包或镜像还需遵守第 4 至 6 条。参见[发布流程](docs/source.md)。
- 独立接入示例可按 Apache-2.0 条款使用、修改和分发。再分发时附带许可证，保留适用声明，显著标明修改。未来独立 SDK 按同一许可单独标注。服务端、内置连接器和界面实现仍属核心代码。
- 复用协议文档时请保留署名、许可链接及已有声明，注明是否修改。有来源链接时请保留。署名示例为「《AgentHub 助手接入与群聊 API》，AgentHub contributors，CC BY 4.0，原文见所用版本的 docs/agents.md，本文有修改」。文档许可不改变独立示例源文件的许可。
- 官方托管、部署和技术支持可单独收费。仓库未授予额外闭源商业许可。另行授权须先取得相关权利人的授权。

## 品牌 / Branding

项目名称、字标和 Logo 的商标权归相应权利人所有。上述许可不额外授予商标权。可据实说明来源或兼容性，未经授权请勿暗示分支、托管站点或安装包由官方运营或背书。此说明不限制许可证授予的著作权使用权限。

No additional trademark rights are granted. Do not imply official endorsement. This does not limit copyright permissions granted under the applicable licenses.

## 第三方声明 / Third-party notices

- [Web 运行时依赖许可 / Web runtime notices](frontend/public/THIRD-PARTY-NOTICES.txt)

- FastAPI 全栈模板的改编部分保留 [MIT 声明](LICENSE.fastapi-template)。
- Microsoft WebView2 相关材料保留[随附声明](clients/windows/LICENSE.WebView2.txt)。分发时另核对实际 SDK 和运行时条款。
- 依赖项、操作系统组件、模型及第三方素材保留各自的条款。上述列表不代表所有依赖项的分发审查均已完成。
