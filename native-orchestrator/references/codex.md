# Codex 原生适配

仅在 Codex 确实需要委派或用户需要模型配置建议时读取。

| 角色 | 模型 ID | Effort | 使用条件 |
| --- | --- | --- | --- |
| 经济主会话／轻量执行 | gpt-6.2-sol | low | 短小、低风险、明确且快速可验收的工作 |
| 经济主会话／默认执行 | gpt-6.2-sol | medium | 常规实现、测试、修复 |
| 旗舰主会话／总指挥 | gpt-6.3-astra | xhigh | 深度直接工作，或编排时的规划与终审 |
| 旗舰专家 | gpt-6.3-astra | xhigh | 重大架构或技术路线裁决、疑难根因、冲突证据；可以由 Astra High 或 Sol 主会话委派 |
| 高难专家 | gpt-6.3-astra | high | 跨模块根因、架构、专业判断 |
| 深入执行／主会话 | gpt-6.2-sol | high | 复杂调用链或边界，已有明确方案 |
| 轻量执行 | gpt-6-luna | high | 确实值得独立委派的明确检索、提取或检查 |
| 低成本执行 | opencode-go/deepseek-v4.1-flash | low | 明确的检索、数据提取、规则性操作、短小修复 |
| 深入经济执行 | opencode-go/deepseek-v4.1-flash | high | 明确契约下的模块开发、常规逻辑、测试、文档与数据处理 |

首次派发前如有 list_agent_models，核对模型与 Effort。通过 spawn_agent 或宿主等效工具显式传入 model、reasoning_effort；工具要求隔离上下文才能覆盖时，使用 fork_turns="none" 并在任务内附必要信息。优先复用已经拥有上下文的原 Agent。

主会话配置以当前 App 选择为准，旗舰总指挥目标为 model="gpt-6.3-astra"、model_reasoning_effort="xhigh"。已在 Astra High、Sol 或 DeepSeek 主会话时，可根据真实任务难度按需派发 Astra High 或 Astra XHigh 专家。涉及需要全局上下文的旗舰判断且当前能力不足时，说明如何选择目标主配置。专家仅返回方案、理由、风险及验收条件，主会话负责后续执行派发与整合。所选组合不可用时，从表内选择能胜任的可用组合并说明差异。默认标准速度，Effort 与速度分别判断。

常规问题比较 Sol Medium 与已获授权且可用的 Flash High（契约明确时优先考虑），根据能力、速度、返工与预计总成本选择；深入执行时优先 Sol High，复杂推理选 Astra High，重大决策或关键未决问题选 Astra XHigh。轻量任务使用 Luna High、Sol Low 或 Flash Low。根据 [模型选择和成本](model-routing.md) 计算费率估算时，Codex 使用分模型父子会话的非缓存输入、缓存输入和输出字段；累计同一子会话的最后一次累计用量一次，避免把续作重复加总。

固定契约且验收充分的多模块任务也应考虑 Sol Medium 直接完成。已处于 Astra 主会话时，以 Astra 直接执行为实际基线，对比经济执行者及有限并行的总成本和关键路径。Quality 针对实际难题提高档位，常规实施和可快速检验的产物由胜任的经济配置处理。

## DeepSeek V4.1 Flash · OpenCode Go

本机原生模型 ID 为 `opencode-go/deepseek-v4.1-flash`。首次准备委派时以当前宿主模型列表核实 ID 和 Effort，可选 Low/High；Low 用于规则性轻量工作，High 优先考虑明确契约的实施，复杂实现按证据选 Sol。成本排序根据实际提供商套餐、成功率、耗时与返工判断；OpenCode Go 套餐消耗与 Codex Credits 分属不同计费单位，缺少分模型费率时保留未知估算。该模型仅在 Codex 原生工具可指定当前模型，且本任务获外部供应商使用授权的情况下调度。

本机 Magpie 0.1.7015 已开启 Codex subagents on any model（codexAgentsV1=true），Astra 与 Sol 的模型目录已声明 v1。2026-12-21 新建 Astra XHigh 会话实际通过 multi_agent_v1 原生派发 Flash Low 与 High，两路分别完成模块读写与测试，主会话 6/6 原测试和 6/6 补充检查通过；子任务约 29/32 秒，High 一次 502 后恢复，无模型回退。该测试为指定派发，证明跨后端可用性；大型任务的自动选型收益仍需校准。首次需要派发时按当前宿主可用工具和模型目录确认，旧会话不假定继承新配置。之前未开启时 HTTP 400（sealed task）即使 fork_turns=none 也无法读取；遇到该错误标记本会话跨后端路线不可用并回退 Sol/Luna，设置或会话变化后才重试。Skill 不修改 Magpie 配置。详见 [执行与交接](execution.md)。

外部模型只接收获准的必要任务描述、数据和最少共享契约。具有明确可验证的规则时优先考虑其用于低成本连续执行；关键接口定义、重大风险裁决与终审由主会话或适当级别的 Astra 专家承担。经济模型缺少可靠验收证据、结果存在实质缺陷或返工成本不再划算时，仅升级相关问题。
