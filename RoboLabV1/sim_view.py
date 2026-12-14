"""MuJoCo controls, applied only on the simulation thread."""
import base64
import io
import json
import os
import queue
import secrets
import threading
import time

import mujoco as mj
from PIL import Image


class StopSimulation(Exception):
    pass


def listen(commands):
    # Agent 确认后才接管输入，后台线程只收指令。
    pending = b""
    while chunk := os.read(0, 1024):
        lines = (pending + chunk).split(b"\n")
        pending = lines.pop()
        for line in lines:
            commands.put(line.strip().decode("ascii"))
    commands.put("stop")


class SimView:
    def __init__(self, env, renderer, stack, web3d=False):
        self.web3d = web3d
        self.env, self.renderer, self.stack = env, renderer, stack
        self.options = mj.MjvOption()
        self.camera = "showcase"
        self.commands = queue.Queue()
        self.control = self.native = None
        self.paused = False
        self.next_frame = 0
        self.error = ""
        self.pushed = None
        self.debug = False

    def start(self, paused=False):
        self.control = secrets.token_hex(16)
        self.paused = paused
        self.debug = paused
        threading.Thread(target=listen, args=(self.commands,), daemon=True).start()
        self.env.task.arm.callbacks.append(self.tick)
        self.tick(self.env.model, self.env.data)

    def draw(self):
        data = self.env.data
        if self.web3d:
            from scene3d import pose
            frame = pose(self.env)
            frame["cubes"]={c:data.xpos[i].round(6).tolist() for c,i in self.env.h.cube_bodies.items()}
        else:
            self.renderer.update_scene(data, camera=self.camera, scene_option=self.options)
            buf = io.BytesIO()
            Image.fromarray(self.renderer.render()).save(buf, "JPEG", quality=82)
            frame = dict(jpeg=base64.b64encode(buf.getvalue()).decode("ascii"))
        print(json.dumps(dict(**frame,
            sim_s=round(data.time, 4), ncon=data.ncon, control=self.control,
            debug=self.debug, paused=self.paused, camera=self.camera, axes=bool(self.options.frame),
            contacts=bool(self.options.flags[mj.mjtVisFlag.mjVIS_CONTACTPOINT]),
            native=self.native is not None, warning=self.error,
            dt_ms=round(self.env.task.arm.substeps*self.env.model.opt.timestep*1000, 3))), flush=True)
        self.error = ""

    def tick(self, model, data):
        # 仅在独立调试模式给方块施加一个控制周期的水平力。
        if self.pushed is not None:
            data.xfrc_applied[self.pushed, :2] = 0
            self.pushed = None
        dirty = False
        while True:
            if self.native is not None:
                if self.native.is_running():
                    self.native.sync()
                else:
                    self.native = None
                    dirty = True
            if dirty or data.time + 1e-8 >= self.next_frame or self.paused:
                begin = time.perf_counter()
                self.draw()
                self.next_frame = data.time + .05
                dirty = False
                if not self.paused:
                    time.sleep(max(0, .05 - (time.perf_counter() - begin)))
            try:
                cmd = self.commands.get(timeout=.15 if self.paused else 0)
            except queue.Empty:
                if self.paused:
                    continue
                return
            dirty = True
            if cmd == "stop":
                raise StopSimulation()
            if self.debug and cmd.startswith("push:"):
                _, color, dx, dy = cmd.split(":")
                self.pushed = self.env.h.cube_bodies[color]
                data.xfrc_applied[self.pushed, :2] = [float(dx),float(dy)]
                return
            if cmd == "step" and self.paused:
                return  # 放行一个控制周期，下次回调继续等待
            if cmd in ("pause", "resume"):
                self.paused = cmd == "pause"
            elif cmd in ("overhead", "showcase"):
                self.camera = cmd
            elif cmd == "axes":
                self.options.frame = mj.mjtFrame.mjFRAME_NONE if self.options.frame else mj.mjtFrame.mjFRAME_BODY
            elif cmd == "contacts":
                flag = mj.mjtVisFlag.mjVIS_CONTACTPOINT
                self.options.flags[flag] = not self.options.flags[flag]
            elif cmd == "native" and self.native is None:
                try:
                    from mujoco.viewer import launch_passive
                    self.native = self.stack.enter_context(launch_passive(model, data))
                    self.native.sync()
                except Exception:
                    self.error = "原生窗口启动失败，请检查本机图形环境。"
