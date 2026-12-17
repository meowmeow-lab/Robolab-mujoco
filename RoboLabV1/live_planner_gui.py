"""Optional Tk interface for the explicitly opted-in local live Ark comparison."""
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
from threading import Thread
import tkinter as tk
from tkinter import messagebox, ttk
from uuid import uuid4
from datetime import datetime

ROOT = Path(__file__).resolve().parent
MAX_REQUESTS = 24
OUTPUT = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "RoboLab" / "planner-reports"


class Window:
    def __init__(self, root):
        self.root = root
        self.queue = Queue()
        self.out = None
        self.busy = False
        root.title("RoboLab · 方舟规划器对照")
        root.geometry("700x490")
        root.minsize(530, 360)
        root.protocol("WM_DELETE_WINDOW", self.close)
        frame = ttk.Frame(root, padding=18)
        frame.pack(expand=True, fill="both")
        ttk.Label(frame, text="用同一个方舟模型对照两个规划器", font=("Segoe UI", 15, "bold")).pack(anchor="w")
        ttk.Label(frame, text="先检查本机配置，不联网。正式试跑只规划，不启动 MuJoCo，不移动物体。", wraplength=610).pack(anchor="w", pady=10)
        self.state = ttk.Label(frame, text="等待检查配置", wraplength=610)
        self.state.pack(anchor="w")
        bar = ttk.Frame(frame)
        bar.pack(fill="x", pady=10)
        self.check = ttk.Button(bar, text="检查配置（不计费）", command=self.preflight)
        self.run = ttk.Button(bar, text="开始限额试跑", command=self.confirm, state="disabled")
        self.open = ttk.Button(bar, text="打开结果文件夹", command=self.open_output, state="disabled")
        for button in (self.check, self.run, self.open):
            button.pack(side="left", padx=(0, 7))
        self.output = tk.Text(frame, wrap="word", state="disabled")
        self.output.pack(expand=True, fill="both")
        root.after(100, self.poll)
        self.preflight()

    def log(self, text):
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.insert("end", text)
        self.output.configure(state="disabled")

    def work(self, mode, args):
        self.busy = True
        self.check.configure(state="disabled")
        self.run.configure(state="disabled")
        self.state.configure(text="正在检查本机配置…" if mode == "preflight" else "正在跑真实模型配对，请保持窗口打开…")
        def worker():
            try:
                python = Path(sys.executable)
                if python.name.lower() == "pythonw.exe" and python.with_name("python.exe").is_file():
                    python = python.with_name("python.exe")
                proc = subprocess.run(
                    [str(python), "-X", "utf8", str(ROOT / "benchmark_live_ark.py"), *args],
                    cwd=str(ROOT),
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                self.queue.put((mode, proc.returncode, proc.stdout or proc.stderr))
            except OSError:
                self.queue.put((mode, 1, "未能启动测试进程，请从同一 RoboLab 环境启动。"))
        Thread(target=worker, daemon=True).start()

    def preflight(self):
        if not self.busy:
            self.work("preflight", ["--preflight", "--smoke"])

    def confirm(self):
        if self.busy:
            return
        if not messagebox.askyesno(
            "确认发起按量计费试跑",
            f"本次使用当前方舟模型凭证，最多 {MAX_REQUESTS} 次请求，每次最多 512 个输出 Token。"
            "\n这不是金额上限，实际费用按方舟计费。仅发送内置测试任务，不移动机械臂。确定运行吗？",
        ):
            return
        try:
            OUTPUT.mkdir(parents=True, exist_ok=True)
        except OSError:
            self.state.configure(text="无法创建本地报告文件夹。")
            return
        self.out = OUTPUT / (datetime.now().strftime("ark-compare-%Y%m%d-%H%M%S-") + uuid4().hex[:6] + ".json")
        self.work("live", ["--allow-paid-api", "--smoke", "--output", str(self.out)])

    def open_output(self):
        if self.out and self.out.is_file() and os.name == "nt":
            try:
                os.startfile(self.out.parent)
            except OSError:
                self.state.configure(text=f"报告保存在：{self.out}")

    def close(self):
        if self.busy:
            messagebox.showinfo("测试还在运行", "请等待当前检查或试跑结束，再关闭窗口。")
            return
        self.root.destroy()

    def poll(self):
        try:
            mode, status, details = self.queue.get_nowait()
        except Empty:
            self.root.after(100, self.poll)
            return
        self.busy = False
        self.check.configure(state="normal")
        self.log(details.strip()[-6000:])
        if mode == "preflight":
            self.state.configure(text="配置检查通过，未调用方舟。" if status == 0 else "配置检查未通过；没有发送模型请求。")
            if status == 0:
                self.run.configure(state="normal")
        else:
            if self.out and self.out.is_file():
                self.open.configure(state="normal")
                self.state.configure(text="本次报告已保存。" if status == 0 else "未全部通过，已保存本次报告。")
            else:
                self.open.configure(state="disabled")
                self.state.configure(text="试跑未生成报告，查看下方返回信息。")
        self.root.after(100, self.poll)


if __name__ == "__main__":
    root = tk.Tk()
    Window(root)
    root.mainloop()
