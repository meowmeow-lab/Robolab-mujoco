"""One isolated MuJoCo trial. JSONL protocol, no model or network calls."""
import base64
import io
import json
import sys
from dataclasses import asdict
from pathlib import Path


def emit(**payload):
    print(json.dumps(payload, allow_nan=False), flush=True)


def run(scene, method, seed, kpa):
    root = Path(__file__).resolve().parent.parent
    sys.path[:0] = [str(root / "src"), str(root / "scripts")]
    import mujoco as mj
    from PIL import Image
    renderer = None
    start = 0
    attempts = 0
    duration = 0

    def observe(model, data, phase):
        nonlocal renderer, start, attempts, duration
        if phase == "start":
            start = data.time
        elif phase != "finish":
            attempts += 1
        if renderer is None:
            renderer = mj.Renderer(model, height=320, width=480)
        cam = mj.MjvCamera()
        mj.mjv_defaultCamera(cam)
        cam.lookat[:] = [0.43, -0.11, 0.08]
        cam.distance, cam.azimuth, cam.elevation = 1.23, 165, -56
        renderer.update_scene(data, camera=cam)
        buf = io.BytesIO()
        Image.fromarray(renderer.render()).save(buf, "JPEG", quality=78)
        duration = round(float(data.time - start), 3)
        emit(phase=phase, attempts=attempts, seconds=duration,
             image=base64.b64encode(buf.getvalue()).decode("ascii"))

    try:
        if scene == "soft":
            from pickplace.soft_grasp import run_soft_trial
            gentle = method == "gentle"
            t = run_soft_trial("force_limited" if gentle else method, kpa * 1000, seed,
                               safety=4.0 if gentle else 6.0, observer=observe)
            result = dict(lifted=t.lifted, peak_force=float(t.peak_force), attempts=t.attempts,
                          compression=float(t.compression) if t.lifted else None, sim_time=duration)
        else:
            from dataclasses import replace
            from evaluate_clutter import run_episode, METHODS
            variants = {"low_release": {"release_z": 0.10}, "firm": {"grip_force": 32.0},
                        "settle": {"settle_time": 0.3}}
            base = "recovery" if method in variants else method
            cfg = replace(METHODS[base], **variants.get(method, {}))
            result = asdict(run_episode(seed, scene, base, observer=observe, config=cfg))
        emit(result=result, version=mj.__version__)
    finally:
        if renderer:
            renderer.close()


if __name__ == "__main__":
    run(*json.loads(sys.argv[1]))
