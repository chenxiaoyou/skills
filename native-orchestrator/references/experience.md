# 本地经验与自适应调度

用户已启用代表性任务的轻量统计。只在非简单任务中、历史可能改变调度判断时查一次；已经有可复用结果则直接使用。完成有代表性的任务后记录已有的可核实统计，包括失败或部分完成的结果。普通小任务、缺少可信信息或工作区无法写入时跳过记录。以实际项目工作区为范围，遵循其目录约定；脚本在日期目录的 `<app>-native-orchestrator-history/` 中保存每项任务一份匿名 JSON。资料包含受控任务类别、模型 ID、档位、工作组数量、结果与耗时等统计，不需要业务文本、文件路径、代码、密钥、完整提示词或会话 ID。

## 查询与记录

通过技能目录的 [experience.py](../scripts/experience.py) 读取标准输入 JSON，传递当前项目工作区的绝对路径。`lookup` 只读最近至多 100 条已记录经验并按三个等级返回实际路线（一级最多六种，二三级各最多三种）：同任务、难度、主模型和档位；同任务、难度、主模型的其他档位；同难度及任务类型或明确相似结构的其他配置。已知任务结构冲突则排除。各主模型、档位、任务类型、结构、实际路线及强制/自动来源分别统计。低等级样本用于分组、风险和能力参考，不能直接混算费用或耗时。缺少匹配样本则按常规策略执行。

查询输入示例（实际使用时替换工作区）：

```bash
python3 <skill目录>/scripts/experience.py lookup <workspace> <<'JSON'
{"platform":"codex","task_type":"multi_module","complexity":"medium","main_model":"gpt-6.2-sol","main_effort":"medium"}
JSON
```

完成后使用相同脚本的 `record` 动作，输入实际执行数据。示例中的耗时和费用仅用于说明字段格式。

```json
{
  "platform": "codex", "task_type": "multi_module", "complexity": "medium",
  "objective": "Balanced", "main_model": "gpt-6.2-sol", "main_effort": "medium",
  "route": "single", "workers": [{"model": "gpt-6-luna", "effort": "high", "count": 1}],
  "duration_seconds": 180, "quality": "passed", "rework_count": 1,
  "billing": [{"unit": "codex_credits", "kind": "estimate", "amount": 8.5}]
}
```

分类值为 `small_fix`、`routine_development`、`mechanical_refactor`、`complex_debug`、`architecture`、`multi_module`、`docs_data` 或 `other`，推理难度为 `low`/`medium`/`high`。路线为 `direct`、`single`、`parallel` 或 `expert_execute`。`workers` 按模型与档位统计独立 Agent 数，续作只计原 Agent；直接执行传 `[]`。仅知道请求模型时填 `worker_models_status: "requested"`，已核实使用的模型默认 `confirmed`。Composer 的档位用 `none`。验收状态为 `passed`、`failed`、`partial` 或 `unknown`；缺失耗时与返工次数填 `null`，缺失费用省略 `billing` 或填 `[]`。只有该计费单位和口径覆盖完整时记录金额，每个计费单位与实测/估算口径各记录一项。脚本只保留定义好的统计字段。重复提交已返回的 `record_id` 时可更新同日记录。

## 调度应用

- 优先参考验收合格样本的中位耗时、费用与返工，失败和未知样本提供风险信号。观察同类方案的样本数量以及当前任务差异。
- 低成本配置反复可靠完成同类任务时优先考虑；较多工作组没有带来实际交付收益时收缩并发；关键缺陷反复出现时提升相关实现档位或安排高级专家处理未决问题。
- 样本不足以支撑普适的模型优劣关系或规模阈值时，以当前任务契约、风险、可用模型与优化目标自主判断。只积累记录，不修改 Skill 的持久规则。社区模型和本机套餐变动后以实际能力及用量为准。

## 可选结构、阶段及模型画像

旧记录仍可读取，未知字段省略。查询可附 coupling (low/medium/high)、workload (small/medium/large)、contract_clarity (clear/partial/unclear)。记录可附这些字段及：

- route_source 为 auto/forced/unknown。指定派发和全程单模型基准属于 forced，主要用于能力、耗时与基准对照。
- first_dispatch_seconds、integration_seconds 分别记录首派发前及最后工作者结束后的实际时长（后者包含必要收尾工作）；main_implementation_share 为主会话承担的实际实施工作量比例 0–1，仅有证据时记录。
- fallback_reason 为 none/implementation/decision/provider/unavailable/environment/permissions/input/unknown。
- observations 为经核实的子任务模型画像列表，每项包含 model、effort、task_type、quality、failure_reason（同上枚举），可选 first_pass 布尔、duration_seconds、rework_count、escalations、tool_successes、tool_failures。只记录已有证据。工具计数仅在范围明确时填；临时供应商或环境失败单独统计，避免当作实现能力失败。

查询同时返回 model_profiles，按同平台近期记录中的模型/档位/子任务类别汇总有效验收、首次完成及已知返工、耗时、升级和工具成功数。未知质量与供应商/环境失败分别计数，不进入有明确质量结果的分母。仅有部分首次完成或工具调用证据时展示样本量。样本数量、缺失值以及实际来源决定参考强度。不得根据单次指定任务推断普适能力。记录不包含业务内容、会话 ID 或文件路径。
