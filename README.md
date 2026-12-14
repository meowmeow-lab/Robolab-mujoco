# RoboLab · MuJoCo 6.0

在工作台输入「检查物理资产」或点击「物理资产」，查看 MuJoCo 模型的质量、惯量、碰撞与摩擦并导出报告。实验中心支持诊断、同种子对照与跨种子验证。

在浏览器中控制 Franka Panda 机械臂完成抓取与堆叠。Python 运行 MuJoCo 物理仿真，Three.js 显示刚体位姿。固定规则可以离线运行，也可以接入火山方舟，用中文描述任务。

![Franka Panda 在 MuJoCo 中抓取方块的仿真画面](media/frame.png)

## 快速启动

使用 Python 3.10 或更高版本、支持 WebGL 2 的浏览器。在 Windows PowerShell 中运行以下命令。

~~~powershell
git clone https://github.com/meowmeow-lab/Robolab-mujoco.git
cd Robolab-mujoco
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\RoboLabV1\start_web.cmd
~~~

其他平台可在已激活的虚拟环境中运行 python -m pip install -e ".[dev]"，再运行 python -X utf8 RoboLabV1/web_server.py。服务只监听本机回环地址，启动后会打开浏览器。请保留终端窗口。

## 试一次抓取

1. 选择「本地规则」，输入「底到顶 蓝绿」，点击「运行仿真」。蓝块应在下，绿块在上。
2. 拖动旋转，滚轮缩放，单击方块查看坐标。进入「调试场景」后可以暂停、单步、显示接触点或按住 Shift 拖动方块施力。
3. 在「任务历史」查看验收结果和关键帧。每个新任务都会重建场景。

## 可选的 AI Agent

在「方舟设置」中填写支持工具调用的模型 ID 和 API Key，也可以在启动前设置环境变量 `ARK_MODEL` 和 `ARK_API_KEY`。Windows 可用 DPAPI 加密保存密钥。其他平台请使用环境变量。

试试「避开红色，从近到远取两个方块堆叠」。确认计划并验收成功后，可以追问「把上次的顺序倒过来」。当前支持单座固定目标台，每种颜色一个方块，仅运行仿真。

AI 模式会将本次指令、观测结果和最近四次成功任务的顺序与筛选条件发送至方舟，可能产生费用。不要在指令中包含密钥或个人信息。任务日志和回放写入本地 RoboLabV1/runs，默认排除在 Git 之外。

## 目录和测试

- [工作台使用说明](RoboLabV1/README.md)涵盖调试、任务记忆和异常处理。
- [物理与感知模块](src/pickplace)包含 RGB-D 检测、逆运动学及机械臂控制。
- [场景与模型](assets)包含 Panda 模型和任务场景。
- [独立演示与评估脚本](scripts)和[测试](tests)可用于复现实验。

~~~sh
python -m pytest -q tests
python -m unittest discover -s RoboLabV1 -p "test_*.py"
~~~

集成测试需要 MuJoCo 渲染环境，模拟方舟回复，不需要密钥。

## 来源与许可

本项目基于 Aron0709 的 franka-pick-place，保留原始 [MIT 许可及版权声明](LICENSE)。RoboLab 扩展了网页三维仿真、交互调试、工具调用、对话记忆和执行验收。

- Franka Emika Panda 来自 [MuJoCo Menagerie](https://github.com/google-deepmind/mujoco_menagerie)，遵循 [Apache-2.0](assets/franka_emika_panda/LICENSE)。
- Three.js 与 OrbitControls 使用 [MIT 许可](RoboLabV1/web/vendor/LICENSE)，随项目离线提供。
