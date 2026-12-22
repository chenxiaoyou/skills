# Cursor / Grok Build 原生适配

仅在 Cursor 确实需要委派或用户需要模型配置建议时读取。允许的型号限定 Grok 4.7 与 Composer 2.5，默认标准速度，显式关闭 Fast。不使用 Auto 或宿主自行选择其他模型的内置角色。

| 角色 | 模型 ID | Effort | 使用条件 |
| --- | --- | --- | --- |
| 经济主会话／默认执行 | composer-2.5 | 不传 effort | 常规开发、测试、文档、明确的轻量操作 |
| 旗舰主会话／总指挥 | grok-4.7 | xhigh | 深度直接工作，或编排时的规划与终审 |
| 高难专家 | grok-4.7 | high | 复杂调查、跨模块根因、风险与逻辑判断 |
| 旗舰专家 | grok-4.7 | xhigh | 重大架构或技术路线裁决、疑难根因、关键证据冲突 |

用本地 Task 或等效原生工具，显式选择模型或已绑定配置。优先使用宿主实际提供的预设，例如 grok-4.7-high、grok-4.7-xhigh、composer-2.5。仅当工具明确支持参数化模型名时使用 grok-4.7[effort=high,fast=false]、grok-4.7[effort=xhigh,fast=false]、composer-2.5[fast=false]。主会话目标 grok-4.7-xhigh 以当前选择为准；需要旗舰编排且主会话不匹配时说明如何切换。XHigh 不可用时可使用 High 并说明。不能限定子模型时由总指挥直接完成；实际模型不在允许范围内则停止该分支并报告，不继续使用其产物。

常规工作优先一个 Composer 工作流。需并发时按相关模块分组；重大取舍优先交回主会话，当前主配置需要更高档专业判断时派发 Grok High 或 XHigh 专家。专家返回决策与执行方案，主会话持续承担调度和交付。Task 的 resume 续作优先复用原返回的 agentId；启动请求 ID 可能不同于实际返回的 Agent ID。只有可继续推进计划或审查时才使用后台 Task，跟踪完成通知直到验收；单一工作流无需后台时前台执行。

Composer 直跑和委派时都应按实际契约验证相关非法输入、状态及失败恢复边界，已知风险仍未解决时由 Grok 定向处理。紧耦合的多模块任务以当前 Grok 直接交付为候选之一；Performance 只有预期缩短端到端时间时才增加 Composer 工作组。Quality 保留 Composer 的常规实施，按复杂推理或重大剩余风险安排 Grok High，存在重大未决证据冲突时考虑 Grok XHigh 裁决。主会话统一验收。

CLI 或工具回报的用量未明确覆盖所有子 Agent 时，只报告已见字段与覆盖范围，不以父会话数据宣称全量账单或节省比例。分模型成本需要实际分模型 Token 记录，不能将混合模型累计 Token 全按 Grok 或 Composer 计算。详见 [模型选择和成本](model-routing.md)。
