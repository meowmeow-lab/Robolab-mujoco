# RoboLab 第二轮：火山方舟真实 API 规划对照

只测试规划过程，不连接 MuJoCo 或真实机器人，不执行抓取。Docker、Colab 或云端运行需要用户在本机环境配置完整方舟凭证，不要把密钥发到聊天、放进命令行或提交仓库。

## 默认先检查，不扣费

在 `RoboLabV1` 下、已装 LangGraph 的 Python 环境：

```
python benchmark_live_ark.py --preflight --smoke
```

这一步只检查依赖和凭证来源，不请求火山方舟，不生成报告，**不验证令牌是否有效或模型是否支持工具调用**。同一 Windows 账户可复用 RoboLab 网页保存的 DPAPI 配置；若通过环境配置，则必须同时给 `ARK_MODEL` 和 `ARK_API_KEY`，不混用。

## 由操作者显式选择付费请求

```
python benchmark_live_ark.py --allow-paid-api --smoke --request-cap 24 --output planner_live_smoke.json
```

- `--smoke`：默认种子只跑最近两块/禁红以及不支持的并排请求，共两对，最多 24 个请求（通常少得多，不是预扣费用）。
- 不传 `--smoke`：同一个种子跑四对，补明确顺序和按远近排序，默认上限 48。若需要第二个种子，`--seeds 3 11 --request-cap 96`。输出只能写新的文件名。
- 每个请求向官方 Chat Completions 端点发送同一模型、共享规划提示、工具 schema 和同一套合成场景；交替谁先开始，尽量削弱顺序的影响，但不宣称抵消缓存或服务抖动。每请求设置 `max_completion_tokens=512`，还限制请求/响应体大小和请求超时。上限不等于美元金额：账单还看输入 Token、缓存命中、部署价格和服务报错时实际用量。
- 不自动重试 HTTP 401/403/429、传输超时、不兼容或返回异常；保留已收集的数据，随后停止发请求。模型返回格式不符合工具 schema 时原先双方共用的、最多一次纠错仍在约束内；它与重试网络请求不同。
- 报告将 `passed`（计划是否按独立期望、或是否显式拒绝）和 `protocol_passed`（是否按需要做 observe/rank 而不是靠本地悄悄补齐）分开；provider 异常时行未评分。比较前先看成对完成多少，不把缺失行当失败成绩。
- 报告不含 Key、模型接入点、原始请求或模型输出；包含工具名、计划、阶段时间、固定合成 fixture ID、请求指纹和每项 token 返回覆盖。未返回记空，不记 0；缓存 token 是输入用量中的子项，推理 token 是输出中的子项，不能重复相加。仅对两边都有相同覆盖且真正成对的样本解读 Token 差异。
- `planner_ms` 对真实 Ark 含完整 HTTP/响应解析，`api_ms` 单独列 HTTP 往返累计。无硬件测验、物理任务成功率或模型训练的结论。

官方格式：[火山方舟 Chat API](https://docs.volcengine.com/docs/ark/chat-api?lang=zh)；[缓存说明](https://docs.volcengine.com/docs/ark/context-cache?lang=zh&redirect=1)。
