# 去掉标记：计划的规则、run.sh 的每一步、回滚、界面核对、ZCode 的数据库和缓存

`usage.jsonl` 只能在 magpie 退出后修改，所以顺序是：生成计划给用户过目 → 等所有 agent 空闲 → 在隔离副本上预演 → 退出 magpie、备份、修改、重启 → 核对数字和界面。`run.sh` 把后四步串起来。

## 1. 计划的规则

`plan.py --all 周期` 选中该周期内所有被计入的记录，按固定规则决定每行动作；也可以不给 `--all`，直接给行号，只处理其中几条（行号来自 `scan.py` 的输出）：

| 记录 | 动作 | 原因 |
|---|---|---|
| 被计入「失败」，0 token、无费用 | `del` 整行删除 | 没有任何用量，删了统计不变 |
| 被计入「失败」，有 token 或费用 | `err` 只去掉 `err` 字段（有 `tries` 一并去掉） | 保住已生成的 token 和费用统计 |
| 被计入「重试后成功」 | `tries` 只去掉 `tries` 字段 | 那是真实的成功请求，`retried_ms` 留着 |
| 同一 route 里 `handed_on` 的失败首试 | 同「失败」规则 | 不计入，但它是这次失败的残留 |

第二段的计划 `imports.py plan` 只处理 `agent` 是 `zcode` 的行，每条的动作固定：摘掉那条消息 `data` 里的 `error` 键。其他 agent 的行会列成 left alone，不去碰。

## 2. run.sh 的五种用法

```bash
bash $S/run.sh check    $W TAG targets.json [zcode-targets.json]   # 空闲检查、dry run、隔离副本预演；什么都不改
bash $S/run.sh apply    $W TAG targets.json [zcode-targets.json]   # 用户同意重启之后：退出 magpie → 备份 → 修改 → 对比 → 拉起
bash $S/run.sh go       $W targets.json [zcode-targets.json]       # check + apply，TAG 自动取下一个没用过的；agent 还在跑就自己等（最多 30 分钟）
bash $S/run.sh rollback $W [TAG]                                   # 撤销某次编辑（默认最近一次）：计划的行放回去，之后追加的记录保留
bash $S/run.sh list     ROOT                                       # 工作区根目录下所有的编辑：TAG、目录、备份、各自的计划、ZCode 行备份在不在
```

TAG 给备份和快照命名：`usage.jsonl.before-edit-$TAG`、`zcode-rows-before-edit-$TAG.json`、`before-$TAG-*`、`after-$TAG-*`。`go` 取的 TAG 是工作区所有日期目录里用过的最大编号加一，所以编号不重复；`check` / `apply` 的 TAG 自己给，撞上已有文件会拒绝。执行时还会把这次的两份计划各另存一份：`targets-$TAG.json`、`zcode-targets-$TAG.json`，同一个目录再做下一次编辑覆盖不了它们。

## 3. check / go 的输出怎么读

依次是：

- `[0] idle check`：`idle.py` 要求网关日志 120 秒没有新记录，且 `~/.codex/sessions`、`~/.minimax/v2/…` 下的会话文件 90 秒没变。`check` / `apply` 不空闲就立刻退出（什么都不改）；`go` 每 15 秒再看一次，最多等 30 分钟。重启会打断正在进行的请求，Codex 那边就会多出新的失败记录，所以宁可等。
- `[1] dry run`：计划里的每一行按哈希对上现网文件。对不上（日志变了）就停。
- `[2] rehearsal`：把两份计划应用到一份隔离副本上（`/tmp/magpie-iso.*`，含 `usage.jsonl`、`settings.json` 和 ZCode 数据库的快照，用完即删），用真实的 `magpie usage` 数改前改后各周期的 errors / retries，两段都数。三处必须对上，否则说明 magpie 改了统计口径、换了用词，或缓存没刷新，计划不可信（回到 SKILL.md 第 1 节用 `scan.py --drop` 重新摸清）：改前 CLI 数出的 errors / retries 不少于计划要去掉的那几个（CLI 换了用词时解析出来全是 0，只看改后一致会误判通过）；预演里“脚本认为还剩多少”和 CLI 改后数出来的一致；第二段的“改前减去计划条数”和 CLI 一致。

## 4. 执行时发生了什么

`[3]` 再拍一次基线快照 → `[4]` 再查一次空闲 → AppleScript 让 magpie 优雅退出（`tell application id "com.yetone.magpie" to quit`，20 秒不行才 `pkill -TERM`）→ 确认进程没了、3425 端口释放 → `[5]` 备份 `usage.jsonl.before-edit-$TAG`（mode 600）、计划另存为 `targets-$TAG.json`（ZCode 的那份为 `zcode-targets-$TAG.json`）→ 只有在线文件与备份逐字节相同时才应用 → 有第二份计划时接着摘 ZCode 的 `error` 并删掉那个会话的导入缓存 → `[6]` after 快照、`diff.py` 对比 → `[7]` `open -a magpie`、等进程和端口回来 → `[8]` 最终检查并打印现网 CLI 两段的 errors / retries。停机约 4 秒。

`diff.py` 正常应该报：deleted = 计划里 `del` 的行数加摘掉的第二段条数，changed = `err` + `tries` 的行数且只变 `tries`、`error`、`error_message` 这几列，new = 0，每个模型的 in / out / cache read / cost 不变，errors 和 retries 归零；摘要对比只剩带 errors / retries 的计数行。出现别的 new 行，或没给第二份计划时 `source=log` 的行变了，说明编辑期间有别的流量，要告诉用户。

出了状况：

- magpie 退不掉：脚本在改文件之前就中止了，什么都不用恢复。
- 应用失败：脚本会自己重新拉起 magpie；看那一句 `the live log is identical to the backup (untouched)`——在就是 `usage.jsonl` 没动过；不在就按提示 `run.sh rollback`。第二段的步骤断在一半时（`imports:` 后面没有 `dropped`），同样用 `rollback` 收拾。
- 想保留某些标记：从计划文件里删掉对应条目再跑；已经被去掉的用 `rollback` 整次撤回。

快照（`before-*`、`after-*`）由 `capture.py` 拍：CLI 文本和全量 CSV，mode 600，账号标识已替换成 `<acct>`。

## 5. 回滚

```bash
bash $S/run.sh rollback $W [TAG]
```

同样先等空闲、先在副本上试：`edit.py rollback` 把计划里的行放回去（删掉的行回到原位，去掉的字段恢复），编辑之后追加的记录原样保留——现网文件必须正好是“改过的备份 + 之后追加的行”，否则拒绝。有 `zcode-rows-before-edit-$TAG.json` 时把那几条消息的 `error` 写回去并删缓存。快照叫 `before-rollback-$TAG` / `after-rollback-$TAG`。

计划用的是那次编辑另存的 `targets-$TAG.json`，没有（更早的编辑）才退回目录里的 `targets.json`。几次编辑都要撤的话从新到旧：先撤了旧的那次，后面那次计划里的行号就对不上，会被哈希检查拦住。哪次编辑在哪个目录，用 `bash $S/run.sh list <工作区根>` 找。

脚本不可用时才手工：用 `run.sh` 之外的方式退出 magpie 后，`cp -p $W/usage.jsonl.before-edit-$TAG ~/.config/magpie/usage.jsonl && chmod 600` 再 `open -a magpie`——这会丢掉编辑之后追加的记录，只能在没有新流量时用。

## 6. 界面核对

CLI 的数字就是概览页的数字，但用户看的是界面，用桌面操作工具确认一下。ZCode 里是 Computer Use（先加载 `computer-use` skill）；其他 agent 用各自的桌面操作工具，没有就跳过这一步，并在汇报里说明只核对了 CLI：

```js
// ZCode
const app = await agent.computerUse.getApp({ bundle_id: "com.yetone.magpie" });
await app.elements();   // 每次点击前重新取：点过之后序号会重排，用旧序号会报 stale
```

- 周期按钮「今天」「7 天」「30 天」「全部」是 button；标签页「概览 / 请求 / 会话 / 上下文」是 radio。
- 概览页的失败 / 重试说明文字不是无障碍元素，要截图看；计数为 0 时那里不再显示失败段。
- 「请求」页的筛选 chip「全部」「失败」「重试后成功」：后者应显示 0 个请求；「失败」列表仍会列出 429 额度拒发、404 模型列表、499 取消这些从未被计入的行，属正常，事先跟用户说清楚。
- 截图里有账号标识，不要抄进回复。
- 看完恢复原样：概览、今天、滚到顶（先点一下列表区域再按 Home）。

## 7. 第二段的失败：ZCode 的数据库和 magpie 的缓存

ZCode 的一条失败就是 `message` 表里一条带 `data.error` 的 assistant 消息（magpie 只看这个字段）。只摘掉 `data.error`：消息、它的 `part`、`model_usage` 和 `turn_usage`（ZCode 自己的账，仍是“已取消”）都不动，magpie 不再计入，token 和费用不变；ZCode 里那条回复只是不再带“已取消”的标记。整条删除也有效（最早删 429 的空消息就是这么做的），但会连带删掉 `part`，有内容的消息不要删。

```bash
python3 -I $S/imports.py plan today --out $W/zcode-targets.json     # 从 CLI 的 CSV 里找到 ZCode 的失败行，定位到数据库里的消息
python3 -I $S/imports.py apply $W/zcode-targets.json --backup $W/zcode-rows-before-edit-TAG.json     # run.sh go / apply 会替你做
python3 -I $S/imports.py restore $W/zcode-rows-before-edit-TAG.json                                   # 放回去
python3 -I $S/imports.py cache --plan $W/zcode-targets.json [--drop]   # 看 / 删那个会话的导入缓存
```

`apply` 先把那几条消息的原始行存进备份文件，再在一个事务里 `UPDATE message SET data=? WHERE id=? AND data=?`，改到的行数对不上就回滚；`data` 用 `json.dumps(d, ensure_ascii=False, separators=(',', ':'))` 重新序列化，逐字还原不了的行不碰。ZCode 运行中也能写（`busy_timeout`）。

magpie 把解析结果缓存在 `~/.cache/magpie/calls-v15/<哈希>.gob`，哈希是 `sha256("<数据库绝对路径>#<session_id>")`，按会话的 `COUNT(id)` 和 `MAX(time_updated)` 判断要不要重读。原地改字段这两样都不变，它会一直沿用旧结果，所以改完要删那个 `.gob`（会话还活跃、行数在涨时下一次刷新也会自然重读）。`run.sh` 在 magpie 退出的窗口里做这件事；magpie 运行时 `imports.py cache --drop` 会拒绝（它内存里还是旧解析，可能再写回去）。同一个隔离 HOME 里第二次运行也会沿用第一次的缓存，所以预演是改完才第一次运行。

单独预演第二段（`run.sh check` 已经包含）：

```bash
T=$(mktemp -d /tmp/zc-iso.XXXXXX); chmod 700 "$T"
mkdir -p "$T/.zcode/cli/db" "$T/.config/magpie"
sqlite3 ~/.zcode/cli/db/db.sqlite ".backup '$T/.zcode/cli/db/db.sqlite'"   # WAL 模式，.backup 才是一致的快照
cp -p ~/.config/magpie/settings.json ~/.config/magpie/usage.jsonl "$T/.config/magpie/"
python3 -I $S/imports.py plan today --home "$T" --out "$T/zcode-targets.json"
python3 -I $S/imports.py apply "$T/zcode-targets.json" --db "$T/.zcode/cli/db/db.sqlite" --backup "$T/rows.json"
python3 -I $S/imports.py cache --plan "$T/zcode-targets.json" --home "$T" --drop
HOME=$T /Applications/magpie.app/Contents/MacOS/magpie usage today | awk '/not through magpie/{p=1} p'
rm -rf "$T"
```

改完用 CLI 确认第二段没有 errors，或 CSV 里 `source=log` 且 `error=true` 的行为 0。
