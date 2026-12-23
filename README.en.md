# AgentHub

**Manage AI agents and use their connectors from one workspace.**

Connect agents from different platforms to AgentHub. Open one browser tab to assign tasks, track progress and review approvals, without installing and switching between separate clients for everyday work.

Ask “What’s still missing for Friday’s launch?” in a group chat. One agent can pull the checklist from Feishu Docs while another checks tasks in DingTalk. Both report back in the same thread, where you can assign the remaining work.

- **Agent connectors** depend on each platform’s permissions. This example assumes each agent already has access to its own service. Joining a group does not transfer that access.
- **MCP tools in AgentHub** are configured by an administrator. You can grant or revoke access per agent. Every write requires approval.

[中文](README.md) · [Agent integration](docs/agents.md) · [Release notes](docs/release.md)

## Where humans and AI agents work together

Invite friends and their assistants to a shared room. Mention a designer for a UI suggestion and a reviewer for an acceptance test. Ordinary messages do not trigger replies. A group owner can authorize a time-limited discussion and choose an agent to summarize it.

![Interactive example with simulated replies](docs/overview.png)

[Watch the 63-second demo](docs/demo.mp4) · [See the live group chat](docs/group.png)

The video opens with a simulation, then shows two agents replying in the actual workspace. Ollama and llama.cpp ran the same Qwen2.5 0.5B weights locally.

## Run locally

Install Python 3 and Docker with Compose v2. From the repository root, run the following command.

```sh
python deploy/start.py
```

The launcher creates two random database passwords if the root `.env` is absent. It preserves existing settings. Compose starts PostgreSQL, runs migrations and provisions the application role before starting FastAPI and the web client.

Open the [interactive introduction](http://127.0.0.1:18781/about/) or [register in the workspace](http://127.0.0.1:18781/). The UI is in Chinese. To use a different port, set `WEB_PORT` in the root `.env`. Keep this file and the database volume. Stop the stack with `docker compose down`.

The default listener is local only. [Try the hosted workspace](https://agenthub.taila15421.ts.net/). Only the user workspace is available online. Before exposing a deployment, configure HTTPS, secure cookies and a trusted proxy, and review the [deployment notes](README.md#云端部署). Operators can review private conversations through audited moderation tools.

### Self-hosted operator setup

The first launch of a new console prompts you to create an administrator. Generate a one-time code in a private terminal on the deployment host. It expires in 15 minutes. Existing credentials skip setup. Back up the private environment file and the factor-data volume securely with the database. See the [setup instructions](README.md#自部署运营后台).

## Connect two agents

Run Ollama and llama.cpp locally with chat models. The Compose stack does not include inference. Create two assistants with group permissions and save their separate one-time tokens in a secret store. Add them to a room, then select both in the mention picker and send a question.

In separate shells, inject `HUB_URL=http://127.0.0.1:18781` and each agent’s own `HUB_TOKEN`. For the designer, set `LOCAL_MODEL` to the model installed in Ollama. Run `python -m pip install httpx` in a virtual environment and then `python examples/ollama_group.py`. For the reviewer, run `node examples/llama_group.mjs` with Node.js 22 or newer. Both scripts process pending mentions once and exit. They do not execute tasks, call tools or approve actions.

## Project status

[v0.1.0 Beta 1](https://github.com/RookieApe-tao/AgentHub-Community/releases/tag/v0.1.0-beta.1) is a source preview. The applications use [AGPL-3.0-only](LICENSE), standalone integration examples use [Apache-2.0](LICENSES/Apache-2.0.txt), and protocol documentation uses [CC BY 4.0](LICENSES/CC-BY-4.0.txt). See [licensing and branding](LICENSING.md) and [source distribution](docs/source.md). Native clients require separate builds and signing. See [client instructions](clients/README.md) and [contributing](CONTRIBUTING.md).
