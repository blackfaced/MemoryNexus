# 小魔

小魔是 MemoryNexus 的可选 macOS 桌面客户端。安装后打开「小魔.app」，点“试个场景”体验模拟事件，或在输入框里和它聊天。右上角铃铛暂停主动冒泡，双箭头收成桌角小猫。省略号菜单可以切换原始底座和微调口吻。

按住小魔或窗口标题可拖动，收起时轻点小魔会展开。松手时自动把位置记在这台 Mac 的应用设置里，下次打开会回到那里。

小魔用前台应用的标识和系统空闲时长触发冒泡。连续击键时保持安静，发言至少间隔 90 秒，相同触发至少间隔五分钟，每小时最多八次。切到 OBS 或 QuickTime 时暂停自动发言。这版没有读取屏幕、麦克风或视频画面。“试个场景”显示的录音电平、进度等都是演示输入。

## 手头的事

打开小魔就会核对这台 Mac 上的 Codex、MiniMax、Kimi 和 DeepSeek（DSH NEXT）。点「手头的事」，或问「谁在等我」「做到哪了」，能看到最近 48 小时的事项及未结请求。选「近两周」可看较早的工作。每个 agent 有自己的最近一步、时间和源会话定位。安静模式仍会同步进度。

小魔运行时每分钟检查一次，也可以手动刷新。退出期间采集会停，再打开时会补读本地 harness 留下的变化，保存每个会话最新可见的进度。Kimi 读取 CLI 和桌面版的任务事件，忽略自动取标题与环境探测。DeepSeek 读取本机 DSH NEXT 的 v4 会话和子 agent 记录。四个来源分别显示最近有任务动作的时间。来源暂时不可用时，面板会标出上次记录。

进度由本地运行事件和 agent 的原话摘要生成。能确认阻塞的批准或同步问卷会排在前面，异步提问和回报中的确认请求另有标记。刚发起的轮次若一直没有后续证据，会标上「后续待核」。同一事项下各个 agent 的状态分别保留。

同一 harness 有明确父子关系的会话会自动归组。两个 harness 的任务标题或任务指令带同一 MemoryNexus 任务号或完整 GitHub 工单链接时，也能归在一起。「跨工具」还会显示同项目里一方报告提交、另一方明确引用的交接，或双方回报指向同一具体文件、同一版本作品的线索。每条线索都带双方最近回报和时间，共用目录本身不足以建立关联。可以点事项右侧的关联菜单确认归组，也可撤销最近一次归组。

采集器用 MemoryNexus 的任务 CLI 写入并读回 `~/.local/share/memorynexus/tasks/xiaomo-harness.sqlite`。本地游标、事项绑定与用于匹配的提交号和文件标记在 `~/Library/Application Support/XiaoMo/harness`。来源读取逻辑在 `harness_sources.py` 和 `native_harnesses.py`，跨工具匹配在 `harness_links.py`。

## 教它说话

小魔自己冒泡时，旁边有个 👍。点一下就会把这句和场景作为你的偏好写入本机 MemoryNexus。展开、收起两种模式都能点。进度播报中的会话标题和负责的工具会换成通用称呼。同一场景下的同一句只攒一个赞，重开小魔可以接着攒。

每新增 8 条不同的点赞样本，小魔会在后台用历次点赞和原有语料重新训练本机 LoRA。新权重通过检查并成功加载后自动启用。训练中新增的赞留到下一轮，失败会保留当前口吻并稍后重试。省略号菜单里可以看攒赞和训练进度。个人模型会生成闲聊、参与选择进度播报的说法，任务事实来自各工具的本地记录。

同一个 👍 也表示「这次提醒来得正好」。小魔记下**冒泡那一刻**的事件类型、来源、事项代号、粗略时段，以及刚回来、刚切应用、停手或空闲的状态。下一次选提醒就会用到这些偏好。几件事撞在一起时，常获赞的普通进展会排得更靠前，在相似时机也可以早点说。已确认的待答请求优先，已经答复的请求会从队列移除。

每次出现的气泡可以赞一次，同一句在另一个时机出现可以再赞。略过会保持中性。以前的赞继续用于训练口吻；时机学习从有现场记录的新赞开始。安静模式、持续输入、录屏和发言间隔仍优先于个人偏好。

你也可以点“教一句”，填场景和你想听的原话。点“预览记忆”查看即将写入的内容，确认后通过本机 MemoryNexus CLI 写进正式反馈账本并读回。再输入完全相同的场景时优先使用你教的原话，撤回的记录会从即时匹配里消失。

双击“更新口吻.command”会从头刷新小语料并训练一个 LoRA。训练使用当前有效的桌宠专用记忆、最近 350 份 Codex 会话文件中符合条件的用户短句、MiniMax 对话中的用户短句，以及交接包内三条场景示例。对历史记录采用整段筛选与短句白名单；中性场景标签经过配写，聊天原上下文不进训练。训练文件在本机生成；重复记录按场景和台词去重，按来源会话划分训练和验证。新版本保存并能重载后才切换。已训练权重的变化需要再次训练；即时记忆则在每次回复时重新读取。

## 本机实测

`docs/本机评估-2026-11-28.md` 是这台 Mac mini M4（10 核 GPU / 16GB）上的实测记录：MLX 底座加载与热推理延迟、微调超参与显存峰值、微调前后 12 组对照（含翻车案例），以及语料校验与渲染器的实测坑。

数字只对同一台机器成立，换机器要重测。

## 构建和安装

本版在 Apple Silicon、macOS 14 或更高版本上运行。准备 Xcode Command Line Tools、Python 3.11，以及带 `task` 命令的 MemoryNexus 本地 CLI。以下命令在本目录执行。

```bash
state="$HOME/Library/Application Support/XiaoMo"
mkdir -p "$state" "$HOME/Applications"
python3.11 -m venv "$state/runtime"
"$state/runtime/bin/python" -m pip install -r requirements.txt
./build.sh "$HOME/Applications"
open "$HOME/Applications/小魔.app"
```

省略输出目录时，`./build.sh` 在当前目录生成应用。Swift 窗口和 Python 脚本随应用一起安装；安装包可独立于 Git 工作目录移动。运行测试用 `"$state/runtime/bin/python" -m unittest discover -s tests`。

## 本机路径和旧版升级

默认使用 `~/Library/Application Support/XiaoMo` 存放运行环境、样本、个人 adapter 和当前版本清单。模型目录是其下的 `models/Qwen3-4B-Base-MLX-4bit/`，交接示例来自可选的 `corpus-spec.zip`。把本地模型放入该目录，或指定其现有位置。缺少交接包时训练使用其余来源。当前口吻以 35% 的 adapter 强度运行。

Finder 启动也会读取这个目录中的 `paths.json`。例如已有反馈账本时，在**第一次打开新客户端前**设置其真实路径。首次安装且没有既有账本时，反馈默认写到 `~/.local/share/memorynexus/xiaomo-feedback.sqlite`。原任务账本默认仍为 `~/.local/share/memorynexus/tasks/xiaomo-harness.sqlite`。

```json
{
  "feedback_ledger": "~/path/to/existing-feedback.sqlite",
  "model": "~/Models/Qwen3-4B-Base-MLX-4bit"
}
```

配置项均可省略。其他键有 `task_ledger`、`corpus_spec` 和 `nexus_cli`。环境变量 `XIAOMO_LEDGER`、`XIAOMO_MODEL`、`XIAOMO_TASK_LEDGER`、`XIAOMO_CORPUS_SPEC` 和 `XIAOMO_NEXUS` 优先。CLI 默认为 `~/.local/bin/memorynexus-feedback-cli`。`XIAOMO_STATE` 可另选状态目录，`XIAOMO_PYTHON` 可另选 Python 解释器。发布源码与测试使用合成样例，个人数据和模型留在本机。
