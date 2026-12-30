# 把它装进你的模型：五条路径

本仓库符合 **Agent Skills** 规范：一个目录 + 一份 `SKILL.md`（YAML 头 `name` / `description`），
其余 `scripts/ references/ workflows/ assets/ schemas/ runtime/ templates/ tests/ prompts/` 都是
SKILL.md 按需引用的附属文件。所以"配置到大模型"本质是两件事：**把目录放到模型能读到的地方**，
以及**确认模型能执行 python**。

前置条件（与模型无关）：

| 项 | 要求 | 缺了会怎样 |
|---|---|---|
| Python | 3.8+，无第三方依赖（`--validate` 才需 `jsonschema`） | 所有脚本跑不了，只剩文档层 |
| ANSYS | 2022R1 及以上，`ansys222` 可执行 | 只能到第 3 道门（生成 + lint），静力/动力门做不了 |
| 路径 | 纯 ASCII、无空格 | 2022R1 及更早版本对中文路径静默失败 |

---

## 路径 1：豆包（本工作台，已生效）

skill 目录放在用户技能根下即可，重开会话后自动出现在技能列表里：

```
~/.doubao/agent_mode/workspace/.user_skills/ansys-apdl-modeling/
```

当前会话里它已经在用（本仓库就是从那目录就地管理的）。换机器时把这个目录整个拷到同一位置。

## 路径 2：Claude Code（本地目录，最省事）

个人级（所有项目可用）：

```bash
mkdir -p ~/.claude/skills
cp -r ansys-apdl-modeling ~/.claude/skills/
```

项目级（跟着仓库走、可提交给同组）：

```bash
mkdir -p <repo>/.claude/skills
cp -r ansys-apdl-modeling <repo>/.claude/skills/
```

Windows（PowerShell）：

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.claude\skills" | Out-Null
Copy-Item -Recurse -Force .\ansys-apdl-modeling "$env:USERPROFILE\.claude\skills\"
```

生效与排查：启动 `claude` 后输入 `/skills` 看列表；改完文件用 `/reload-skills`。
Claude Code 会监听技能目录，但目录名会变成斜杠命令名，**不要**取名 `synced`（保留字）。

## 路径 3：claude.ai 网页 / Claude 桌面

1. 把**目录本身**打成 zip（zip 根下就是 `ansys-apdl-modeling/`，不能多套一层）：
   ```bash
   zip -r ansys-apdl-modeling.zip ansys-apdl-modeling \
       -x "ansys-apdl-modeling/references/*.pdf" -x "*/.git/*"
   ```
2. 账号需 Pro / Max / Team / Enterprise，且 **Settings → Capabilities** 里开启
   "Code execution and file creation"。
3. **Settings → Capabilities → Skills → Upload skill**（桌面版是 Customize → Skills → Add → Upload skill），
   选上面那个 zip。
4. 上传后在 Skills 列表里**手动打开开关**，再用一句会触发的话试：
   "用 ansys-apdl-modeling 技能给这个两跨导线建个模型"。

注意：这条路要求模型能跑 python，否则它只能读文档、不能跑 `gen_apdl.py`。

## 路径 4：Claude API / 自建 agent

三种方式任选：

- **Skills API**：`POST /v1/skills` 上传，请求里在 `container` 带 `skill_id`，需 beta 头
  `code-execution-2025-08-25`、`skills-2025-10-02`、`files-api-2025-04-14`。
  Python SDK 可用 `client.beta.skills.create(display_title=..., files=files_from_dir("<dir>"))`。
- **Managed Agents**：在 agent 的 `skills` 数组里挂，或从 GitHub 仓库挂载。
- **自己写 agent**：把 `SKILL.md` 正文塞进系统提示，把 `references/*.md` 做检索，
  脚本用子进程调（本仓库脚本全是 CLI，输出可解析）。这也是接本地模型（vLLM / Ollama）最稳的方式。

## 路径 5：没有 skill 机制的模型（ChatGPT 网页、GPTs、Codex CLI、Cursor/Cline）

这些没有"技能目录"概念，按三层自己搭：

| 层 | 放什么 | 怎么放 |
|---|---|---|
| 指令层 | `install/system-prompt-compact.md`（精简版规则，约 1k token） | 贴进 Custom Instructions / 系统提示 / GPTs 的 Instructions |
| 知识层 | `references/*.md`、`workflows/*.md` | 上传成 GPT 知识库 / Project 文件 / 仓库内上下文 |
| 执行层 | `scripts/*.py` | 让 agent 在本机跑（Codex CLI、Cursor、Cline 可以）；纯聊天窗口跑不了，只能让它照着规格手写 APDL——那就退化成"知识库"，别指望它自检 |

- **Codex CLI / Cursor / Cline**：把 `install/AGENTS.md` 放到项目根（或改名为 `AGENTS.md` 放仓库根），
  它会按里面的指引先读 `SKILL.md` 再动手。
- **ChatGPT 网页**：只能走指令层 + 知识层，且**不要**让它"凭记忆写 KEYOPT"——本仓库
  `references/element-reference-verified.md` 已把可核对的条目固定住，直接要求它只引用这份。

---

## 打包分发（自己的仓库/分享）

```bash
python3 scripts/build_package.py                 # → dist/ansys-apdl-modeling-<ver>.zip + dist/manifest.json
python3 scripts/build_package.py --verify <已安装目录>   # 逐文件比对，确认装进去的就是包里那个
```

打包是确定性的（文件排序、时间戳固定），同内容两次打包 sha256 相同，便于核对；
`references/*.pdf` 会被排除并写进 `manifest.json` 的 `excluded`。

## 装完怎么验（三步，别跳）

```bash
# 1 结构合规（frontmatter、目录）
python3 <skill-creator>/scripts/quick_validate.py .

# 2 脚本在本机可用（不需要 ANSYS）
python3 scripts/model_check.py assets/specs/single_span_ice.json
python3 tests/run_regression.py          # 期望 FAIL 0 / PASS 6 / SKIP 3

# 3 模型是否真的会调用
#   问它："你能用哪些技能？" 再问："用 ansys-apdl-modeling 建一个 200 m 覆冰导线模型"
#   看它是否先要任务书/规格，而不是直接吐 APDL
```

## 常见坑

| 现象 | 原因 | 处理 |
|---|---|---|
| 上传后模型从不主动用 | `description` 与你说话的方式不匹配 | 说明里补上你的口头语（"建模""命令流""导线"）；或直接点名技能 |
| 上传 zip 报错 | zip 里多套了一层目录 / `SKILL.md` 名字大小写不对 | 重新打包，zip 根下必须是 `ansys-apdl-modeling/SKILL.md` |
| 脚本一跑就报找不到文件 | 工作目录不在算例目录 | 脚本用绝对路径，或先 `cd` 到算例目录 |
| ANSYS 跑完没有结果文件 | 路径含中文/空格 | 挪到 `D:\ANSYS_Work\run\` 这类纯 ASCII 目录 |
| 包里带 12.9 MB 手册导致上传超限 | `references/ansys-command-reference-r12.pdf` 版权归 Ansys，且体积大 | 打包时排除（`.gitignore` 已排除，zip 命令要显式 `-x`） |
