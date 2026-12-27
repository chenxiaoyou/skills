---
name: magpie-usage-markers
description: "查 magpie 用量页「N 次失败 · N 次重试后成功」标记的原因（只读），以及在用户明确要求时去掉这些标记：按行改 ~/.config/magpie/usage.jsonl，第二段的失败只摘掉 ZCode 数据库里那条消息的 error 字段，含空闲检查、预演、备份、重启 magpie。用户问 magpie 的失败、重试、errors 是什么、为什么出现、要不要紧、有没有多花钱，或说去掉、不显示、删除、解决这些标记、“做法同上次”时使用。"
---

# magpie 的「N 次失败 · N 次重试后成功」标记

先分清用户要哪条路线：

- **查原因**：问是什么、为什么出现、要不要紧、有没有多花钱。全程只读，不改任何文件，不退出 magpie。`scan.py` 对数字 → `why.py` 取证据 → 按第 4 节给结论。怎么读记录、原因对照表、不够时用的手工命令在 `references/records.md`。
- **去掉标记**：明确说去掉、不显示、删除、解决这些标记，或“做法同上次”。会改 `~/.config/magpie/usage.jsonl` 并重启 magpie；失败在第二段时还要动 ZCode 自己的数据库。走第 3 节；每一步的输出怎么读、出了状况怎么办、回滚在 `references/edit.md`。

只说“又失败了”按查原因处理，在结论末尾问一句要不要去掉；用户没有明确说要，就不动文件。

脚本都在本 skill 的 `scripts/` 下：

```bash
S=<SKILL.md 所在目录>/scripts   # 本项目里就是 .agents/skills/magpie-usage-markers/scripts，相对工作区根目录
```

改过 `scripts/` 里的文件，先跑自检再动现网：`python3 -I $S/selftest.py`，用的是合成数据，不读现网日志、不调 magpie。

## 1. 先把数字对上

```bash
python3 -I $S/scan.py 7d   # today | 7d | 30d | all，用户说哪个周期就传哪个
```

输出：文件概况、`scan` 与 `magpie usage` CLI 的一致性对照、按天统计、两段里被计入的记录（第一段带 `usage.jsonl` 行号；第二段是 CLI 的 CSV 里 `source=log`、`error=true` 的行）、涉及的每个 route 的全部行、不计入的错误分类，最后是概览卡片那个加法。

- 两段的数字都必须和 CLI 一致。不一致说明 magpie 改了口径：`scan.py --drop 7d` 逐行验证，再回来修 `scan.py` 的 `is_error` / `is_retry`（`plan.py`、`edit.py`、`why.py` 用的都是这一份），改完跑自检。
- CLI 分两段，各有自己的 errors：第一段是经过网关的请求（`usage.jsonl`）；第二段 `not through magpie` 是 ZCode、MiniMax Code、Antigravity 自己的请求，magpie 从它们各自的会话文件读来。概览页顶上的卡片把两段合在一起，用户在概览页看到的「N 次失败」是两段之和，先说清哪几条在哪一段。
- `today`、`7d`、`30d` 按本地日历日算；用户在界面上看到的是「今天」「7 天」等按钮对应的数字。
- 「清除用量」不删记录，只在 `settings.json` 的 `usageCleared` 记一个时间点，所以 `all` 不等于整个文件。

## 2. 查原因

```bash
python3 -I $S/why.py 7d   # 周期同上
```

按时间簇列出：被计入的记录和它们各自的读法（链路 / 服务端 / 本机代理 / 模型没按格式回答）、magpie `app.log` 当时的断线和重发、前后有没有睡眠唤醒、Wi-Fi 日志里有没有漫游或断链、系统代理指向哪，末尾给一两句提示。它只收证据，结论按 `references/records.md` 的对照表下；证据不够时用那份参考里的手工命令。

## 3. 去掉标记

顺序：计划给用户过目 → 用户同意后一条命令等空闲、预演、执行 → 核对界面。

```bash
W=<工作区根>/$(date +%Y-%m-%d)/<agent>-magpie-usage-edit   # 任务目录，按工作区的输出规则建（没有这类规则就任选一个）；mkdir -p
python3 -I $S/plan.py --all 7d --out $W/targets.json           # 第一段：删 0 token 的失败行，或只去掉 err、tries 字段
python3 -I $S/imports.py plan 7d --out $W/zcode-targets.json   # 第二段有 ZCode 的失败时才需要：只摘掉那条消息的 error 字段
```

把计划的表格和汇总告诉用户（删几行、去几个 err 和 tries、摘几条 error；覆盖几条失败、几次重试）。想保留某几条标记，从计划文件里删掉对应条目。只有第二段要改时，第一份计划传一个空数组（`echo '[]' > $W/targets.json`）。计划里每行带哈希，日志变了计划就作废，所以每次都重新生成。

用户同意后（agent 还在跑就放后台，它自己等，最多 30 分钟）：

```bash
bash $S/run.sh go $W $W/targets.json [$W/zcode-targets.json]
```

`run.sh go`：等所有 agent 空闲 → 隔离副本里预演、用真实 CLI 数一遍 → 退出 magpie、备份、修改、前后快照对比、重新拉起 → 打印现网两段的 errors / retries。停机约 4 秒。输出怎么读、回滚（`bash $S/run.sh rollback $W`）、界面核对，都在 `references/edit.md`。更早的编辑在哪个目录、还能不能撤，用 `bash $S/run.sh list <工作区根>` 看。

## 4. 给用户的结论

**查原因**：按时间簇给原因，不逐条罗列。每簇说清：几条失败、几次重试后成功、在做什么请求时出的、原因属于链路还是服务端、有没有多花钱。费用看 `why.py` 每簇的 usage 一行：默认失败首试 0 token、0 费用；带 usage 的失败（例如 `composer_predictions` 没按格式回答）花了 token，照常计入统计；带 `usage_unknown` 的是回答中途断开，生成过的内容没记进统计，账号那边算没算看不出来。`why.py` 报有不认识的错误时，那几条按 `references/records.md` 的对照表自己判断。最后给一句可操作的建议，例如：

- 完全唤醒后等三四分钟再开 agent（唤醒后头一两分钟 Wi-Fi 在重连，几乎必失败）。
- 醒着、Wi-Fi 稳定的时候还成簇失败，去 FlClash 里换 chatgpt.com 走的节点。
- OpenAI 侧重启、429 额度保护不用处理。

**去掉标记**：改前改后的数字（今天 / 7 天，两段）、删了几行、去掉了几个 err 和 tries、摘了几条 error、备份路径（工作区里的 `usage.jsonl.before-edit-$TAG`、`zcode-rows-before-edit-$TAG.json`）、重启的时间段、其他记录的 token 和费用未变。第二段动过的话再说明：ZCode 自己的记录没动，那条回复只是不再带“已取消”的标记。概览卡片上剩下的「N 次已取消」是 499 取消，不是失败。

## 红线

- 查原因全程只读：不改任何文件，不退出或重启 magpie。只有用户明确说去掉，才走第 3 节。
- 不要用 magpie 的「清除用量」。它不删记录，只在 `settings.json` 写一个 `usageCleared` 时间点，让之前的所有用量都消失。用户要的是只去掉标记。
- 不要动 `~/Library/LaunchAgents/com.yetone.magpie.plist`，重启只用 `run.sh`（它用的是 `open -a magpie`）。
- 只在 `idle.py` 通过时退出 magpie；不要绕过 `run.sh` 手工退出或改文件。
- 只改计划里的行；`del` 只允许 0 token 的行（`edit.py` 会拒绝）。
- 第二段 `not through magpie` 的失败来自各 agent 自己的会话文件（例如 ZCode 被打断时留下的 `Model request was cancelled.`，在 `~/.zcode/cli/db/db.sqlite`），改 `usage.jsonl` 对它们无效。用户明确说要把它们也解决时，用 `imports.py` 只摘那条消息的 `error`，不删消息；别的 agent 的会话文件仍然不动。
- `usage.jsonl` 的 `host`、CLI 模型行里的 `@ …` 是 ChatGPT 账号标识，不写进给用户的文字；`capture.py` 拍的快照已脱敏，更早的或手工拍的文件不一定是，任何快照都不要原样贴出来。
- 隔离副本（含账号标识）由脚本在 `/tmp/magpie-iso.*` 创建并删除；脚本被中断后用 `ls -d /tmp/magpie-iso.* 2>/dev/null` 确认没有残留。
