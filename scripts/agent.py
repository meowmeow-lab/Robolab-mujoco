"""中文指令到 MuJoCo 叠方块任务。只在仿真中执行。"""
import argparse
from contextlib import nullcontext
from getpass import getpass
import json
import os
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pickplace.scene import CUBE_COLORS

NAMES = dict(zip(CUBE_COLORS, "红绿蓝黄"))
URL = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
DEFAULT_MODEL = "deepseek-v4-1-flash-economy-261017"
PROMPT = """你是仿真叠方块指令解析器。仅输出一个 JSON 对象，不加 Markdown。
只有 red、green、blue、yellow 各一个，只支持将指定方块依次放在固定目标台叠成一摞。
例如“红色放在蓝色上面”输出 {"colors":["blue","red"]}，顺序必须从底到顶。
只放一个到目标台也可以。全部叠起来未指定次序时按红绿蓝黄。
要求并排、旁边、其他位置、未知颜色、重复方块、指令不明确或无关时，
输出 {"error":"简短中文原因"}。禁止自行替换目标或忽略条件。"""


def validate(plan):
    if isinstance(plan, dict) and set(plan) == {"error"}:
        raise ValueError(str(plan["error"])[:160])
    if not isinstance(plan, dict) or set(plan) != {"colors"}:
        raise ValueError("需要仅包含 colors 的计划")
    colors = plan["colors"]
    if not isinstance(colors, list) or not 1 <= len(colors) <= 4 or any(c not in CUBE_COLORS for c in colors):
        raise ValueError("只能选择红、绿、蓝、黄方块")
    if len(set(colors)) != len(colors):
        raise ValueError("每种颜色只有一个方块")
    return tuple(colors)


def ark(command):
    model = os.getenv("ARK_MODEL") or DEFAULT_MODEL
    key = os.getenv("ARK_API_KEY") or getpass("方舟 API Key（隐藏输入，仅本次有效）：").strip()
    if not model or not key:
        raise ValueError("缺少方舟模型 ID 或 API Key")
    body = {"model": model, "messages": [{"role": "system", "content": PROMPT},
                                        {"role": "user", "content": command}]}
    req = Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json",
                                                  "Authorization": "Bearer " + key})
    try:
        with urlopen(req, timeout=60) as response:
            content = json.load(response)["choices"][0]["message"]["content"]
        return validate(json.loads(content))
    except HTTPError as exc:
        hint = {401: "检查 API Key", 403: "检查模型权限", 404: "检查模型 ID", 429: "检查额度或稍后重试"}
        raise ValueError(f"方舟 HTTP {exc.code}，{hint.get(exc.code, '检查模型和请求配置')}") from exc
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("模型未返回预期的 JSON 计划，已停止") from exc


def simulate(colors, seed, show):
    import mujoco
    import numpy as np
    from pickplace.perception import OverheadCamera
    from pickplace.scene import CUBE_HALF_SIZE, TARGET_HALF_SIZE, TARGET_PAD_TOP, SceneHandles, load_model, reset_episode
    from pickplace.task import PickPlaceTask

    model = load_model()
    data = mujoco.MjData(model)
    handles = SceneHandles.from_model(model)
    reset_episode(model, data, handles, np.random.default_rng(seed))
    camera = OverheadCamera(model)
    try:
        task = PickPlaceTask(model, data, handles, camera)
        if show:
            import mujoco.viewer
        with (mujoco.viewer.launch_passive(model, data) if show else nullcontext()) as viewer:
            if viewer is not None:
                start = time.perf_counter() - data.time

                def sync(_, d):
                    if not viewer.is_running():
                        raise SystemExit("已关闭仿真")
                    viewer.sync()
                    time.sleep(max(0, start + d.time - time.perf_counter()))

                task.arm.callbacks.append(sync)
            log = task.run(colors)
            task.arm.step(0.5)
            # 仅在执行结束后用仿真真值核对指定层高和目标区域。
            success = True
            for level, color in enumerate(colors):
                pos = data.xpos[handles.cube_bodies[color]]
                z = TARGET_PAD_TOP + (2 * level + 1) * CUBE_HALF_SIZE
                ok = (log.cubes[color].placed and np.all(abs(pos[:2] - handles.target_xy) <= TARGET_HALF_SIZE)
                      and abs(pos[2] - z) < 0.01)
                print(f"第 {level + 1} 层 {NAMES[color]}色：{'到位' if ok else '未到位'}", flush=True)
                success = success and bool(ok)
            if viewer is not None:
                print("关闭窗口即可退出。", flush=True)
                while viewer.is_running():
                    task.arm.step(0.05)
            return success
    finally:
        camera.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--command", help="发送给方舟的中文指令")
    group.add_argument("--order", help="离线指定从下到上的颜色，例如 蓝红")
    parser.add_argument("--viewer", action="store_true", help="打开仿真窗口")
    parser.add_argument("--dry-run", action="store_true", help="只查看计划")
    parser.add_argument("--seed", type=int, default=3)
    args = parser.parse_args()
    try:
        if args.order is not None:
            mapping = {v: k for k, v in NAMES.items()}
            colors = validate({"colors": [mapping.get(c) for c in args.order.strip()]})
        else:
            command = (args.command if args.command is not None else input("请输入叠方块指令：")).strip()
            if not command:
                raise ValueError("请输入指令")
            colors = ark(command)
    except (ValueError, OSError, EOFError) as exc:
        parser.exit(2, f"未执行：{exc}\n")
    print("目标台从下到上：" + " → ".join(NAMES[c] for c in colors), flush=True)
    if not args.dry_run and not simulate(colors, args.seed, args.viewer):
        parser.exit(1, "任务未完全成功。\n")


if __name__ == "__main__":
    main()
