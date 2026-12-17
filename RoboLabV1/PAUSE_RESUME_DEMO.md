# 审查暂停、进程退出与恢复（离线原型）

这不是生产工作台的审批更改。当前工作台用 RAM 中的 PENDING 审批队列和活跃子进程，审查窗口约 60 秒；服务/子进程退出后原计划不能原地恢复。这个原型单独检验一份已生成的堆叠计划如何跨进程恢复。没有启动 MuJoCo、没有调用模型、没有发外部动作。

- 两版都把任务 ID、不可变计划、审批状态和一次性票据的哈希写进本机 `gate.sqlite3`。SQLite 条件更新只允许一个持票进程完成审批。审批本身不等于下发。禁止把真实 API 密钥写进这里。
- **原生**：恢复进程从审批账本读取计划和状态，再执行程序控制分支。
- **LangGraph**：此外用官方 `SqliteSaver` 把流程位置写入 `graph.sqlite3`，在 `review` 节点执行 `interrupt()`，另一个进程用相同任务 ID 作 thread_id 并用 `Command(resume=...)` 恢复。不把一次性票据、方舟密钥、模型对象或对话内容放进 checkpoint；显式禁用 pickle 回退与外部 LangSmith 追踪。节点在 interrupt 前没有副作用，重放该节点不会生成新计划。
- 两版使用同一个可幂等写入的模拟下发标记。它只是在同一 SQLite 事务里插一条唯一记录并标记完成；不代表向真实机器人发送命令具备 exactly-once 语义。进程在确已下发而结果未知时，真实系统仍须独立复核，不应盲重试。
- 审批记录与图是两个 SQLite 文件，不对外提供账号、网络服务、票据恢复、过期策略或生产级故障覆盖。图 checkpoint 缺失时，可用已提交、已批准的不可变计划重建模拟流程；不会重新跑模型。

从 `RoboLabV1` 运行：

```
python -m pip install "langgraph>=1,<2" "langgraph-checkpoint-sqlite>=3,<4"
python -m unittest -v test_pause_resume_compare
python pause_resume_compare.py --dir .review-demo pause native green blue
python pause_resume_compare.py --dir .review-demo status <task_id>
python pause_resume_compare.py --dir .review-demo approve <task_id>
python pause_resume_compare.py --dir .review-demo resume <task_id>
```

`pause` 输出包含一次性的本地票据，`approve` 启动后把它输入到标准输入，不要发聊天或保存日志。把 `native` 换为 `langgraph` 就是实验另一组。本测试每个子命令启动新进程，验证未授权拦截、用错任务票据、重复与竞争审批、审批后尚无下发、重启恢复与重复恢复只有一个模拟下发。
