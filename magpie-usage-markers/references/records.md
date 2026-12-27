# 怎么读这些记录，原因怎么对

`why.py` 的输出按下面的读；它没收到的证据，用第 3 节的命令手工取。

## 1. 一次请求是一条 route

一次请求 = 一个 `route_id`。magpie 内部重试不换 `route_id`：每次失败后继续重试的首试各占一行，带 `handed_on: true`、0 token；最终那一行带 `tries` 和 `retried_ms`。Codex 自己重发会换新的 `route_id`，所以“同一分钟内几个不同 route 连续失败”是 agent 在重发同一轮。

被计入「失败」的记录：有 `err`，且不是 499 取消、不是 `rejected`（magpie 拒发）、不是 `handed_on` 首试、不是 `kind: model_list`。
被计入「重试后成功」的记录：`tries > 1` 且没有 `err`。`tries: 3` 的最终行若仍失败，算失败不算重试。
有 `retried_ms` 但没有 `tries` 的行是 WebSocket 连接池的静默重发，不计入。

同样是回答中途断开（`connection lost mid-reply`）：首试还没收到任何内容（没有 `ttft_ms`）时 magpie 替 agent 重发，成功就是一条 `handed_on` 加一条带 `tries` 的最终行；已经开始回了（有 `ttft_ms`）就没法重发，magpie 把错误交给 agent，Codex 会自己再发一遍（新的 `route_id`），那一条计入失败，带 `usage_unknown: true`。

失败的首试都是 0 token、没有费用。回答中途断开的最终行也是 0 token，并带 `usage_unknown: true`：已经生成的那部分没记进统计，账号那边算没算从这里看不出来。带 token 的失败到目前为止只有模型没按格式回答这一种（`composer_predictions`，几十万 cache-read token），那部分用量照常计入。`why.py` 每簇的 usage 一行列的就是这些例外。

## 2. 记录本身：对照表

`status`、`upstream_status`、`err`、`err_type`、`ms`、`ttft_ms` 基本能定型：

| 记录长什么样 | 含义 | 原因方向 |
|---|---|---|
| 502 `Post "https://chatgpt.com/backend-api/codex/responses": EOF`，`tries` 多 | 请求刚发出去连接就断 | 本机到 chatgpt.com 的链路：刚唤醒时 Wi-Fi 还没稳，或代理节点、线路抖动 |
| 200 `ChatGPT: connection lost mid-reply (unexpected EOF)` | 流式回答中途断开 | 同上；几 MB 的大请求更容易 |
| `StatusServiceRestart`、`refused the WebSocket` | OpenAI 侧重启 | 服务端，重试就好 |
| 529 `Our servers are currently overloaded` | OpenAI 过载 | 服务端 |
| `write tcp 127.0.0.1:...`、`read tcp ...->127.0.0.1:7890: read: connection reset by peer` | 和本地代理端口之间的那条连接读写失败 | 代理客户端本身（`scutil --proxy` 里系统代理指向的那个端口），不是节点或线路 |
| `prediction: no {"suggestion"} in the model's answer`（`composer_predictions`） | 模型没按格式回答 | 偶发，无影响 |
| `gpt-image-2` 的 `/images/edits` EOF | 图片编辑请求断开 | 同链路 |

成簇的判断：安静几小时后短短十几分钟里断几次，而机器没睡、Wi-Fi 没动，就是代理节点或对端在断长连接；成簇紧跟在一次完全唤醒之后，是 Wi-Fi 还没稳；只有一两条 `StatusServiceRestart` 或 529，是服务端。

## 3. why.py 之后还要深挖：日志和机器状态

**magpie 日志**。`~/Library/Logs/magpie/app.log`，时间格式 `2026/12/26 22:10:06`（本地时间）。按失败时刻前后几分钟取，重点看：`connection lost mid-reply`、`the kept socket failed before the reply`（保留的上游 WebSocket 在回答前断了，magpie 把这一轮整个重发，不计入）、`refused the WebSocket … its turns go over HTTP for 10m0s`（WebSocket 被拒后 10 分钟内改走 HTTP）、`responses socket … N bytes received`（同一轮被重发几次、多大）。

```bash
awk '$1=="2026/12/27" && $2>="14:50:00" && $2<="15:05:00"' ~/Library/Logs/magpie/app.log | grep -iE 'mid-reply|kept socket|refused the WebSocket|bytes received|failed' | cut -c1-200
```

**机器状态**。失败成簇出现时才需要，用来区分“链路问题”还是“服务端问题”：

```bash
# 睡眠/唤醒。DarkWake 是维护性唤醒，网络只通几十秒；Wake … pwrbtn 是用户按电源键完全唤醒
pmset -g log | grep -E '^.{26}(Sleep|Wake|DarkWake)[[:space:]]' | grep -vE 'Assertions|Wake Requests' | grep '^2026-12-27 '

# Wi-Fi。必须写 /usr/bin/log：zsh 里裸的 log 是内建命令，只会报 too many arguments。
# channel score、Per-MLO link stats 每 3～5 秒一条，SC: … AirPort/BSSID 的 Changed keys 约每 8 分钟刷新一次，都是噪声。
# 窗口取失败时刻前后两分钟；Roam、deauth、LinkDown、channel change 这类才是漫游或断链，没有就是 Wi-Fi 没动
W=$(mktemp); /usr/bin/log show --style compact --start '2026-12-27 14:50:00' --end '2026-12-27 14:54:00' --predicate 'process == "airportd"' > $W 2>&1
grep -iE 'roam|deauth|disassoc|link (down|up)[^a-z]|channel change|reassoc|assoc (failed|complete)|beacon loss|heartbeat' $W | grep -viE 'REACHABILITY|auto-?join' | head -20
sed -nE 's/^.{11}([0-9:]{8}).*(channel score.*)$/\1 \2/p' $W | head -30   # chq、tx-loss、rx-loss 是 1～5 的评分（越大越好），p95-lat 是毫秒
rm -f $W
system_profiler SPAirPortDataType | grep -E 'Status|Channel|Signal'      # 当前状态

# 代理
scutil --proxy                                                        # 系统代理指向哪
ps -o lstart=,command= -p "$(pgrep -x FlClash)"                        # 代理客户端跑了多久；FlClash 换成实际在跑的那个
```

代理客户端一般不留日志（FlClash 就不留），所以本机只能看到“到 127.0.0.1 之前”这一段；是节点还是线路的问题，本地分不出来。

## 4. 不计入失败、但用户可能在「请求 → 失败」列表里看到的

- 429 `every account held: set not to spend its credits`：ChatGPT 账号的额度窗口用完，magpie 拒绝继续发。是保护，不是故障，等窗口重置。
- 499 `the agent canceled the request`：agent 自己取消。
- `kind: model_list` 的 404/EOF（日志里是 `fetching its list again failed`，沿用旧列表）：暗唤醒时常见。
- 第二段 `not through magpie` 的失败：例如 ZCode 的一轮被用户打断时（按了停止，或它还在生成时又发了新消息），会留下 `Model request was cancelled.`；这类记录不在 `usage.jsonl`。ZCode 的在 `~/.zcode/cli/db/db.sqlite`：magpie 只读 `message` 表每条消息的 `data` JSON（`SELECT data FROM message WHERE session_id = ?`，再读它的 `part`），有 `data.error` 就计一次失败，不读 `model_usage`、`turn_usage`。CLI 的 CSV 里 `agent` 是 `zcode` / `minimax-code` / `antigravity`，`error_message` 写着原因。去掉它们的方式见 `edit.md` 第 7 节。
