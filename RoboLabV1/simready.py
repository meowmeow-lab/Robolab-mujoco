"""Offline SimReady checks on the project's trusted MuJoCo assets."""
from pathlib import Path
import sys
import threading
import math

ROOT = Path(__file__).resolve().parents[1]
LOCK = threading.Lock()
TITLES = {"pick_place_scene.xml":"方块抓取", "bin_scene.xml":"杂乱料箱 · 种子 0",
          "soft_scene.xml":"柔性海绵 · 6 kPa"}


def inspect_model(m):
    import mujoco as mj
    import numpy as np
    rows, nodes = [], set()

    def record(name, kind, mass, inertia, masks, friction, density=None):
        notes = []
        if mass is not None and (not math.isfinite(mass) or mass <= 0):
            notes.append("质量异常，请检查 mass 和 density")
        if inertia and (not all(map(math.isfinite,inertia)) or min(inertia)<=0
                        or 2*max(inertia)>sum(inertia)+1e-10):
            notes.append("请核对主惯量和模型尺寸")
        if not masks:
            notes.append("常规碰撞关闭，请核对掩码和显式接触对")
        elif any(not math.isfinite(v) or v<=0 for v in friction):
            notes.append("请核对滑动摩擦系数")
        def finite(v):
            return v if v is not None and math.isfinite(v) else None
        rows.append(dict(name=name,kind=kind,mass=finite(mass),density=finite(density),
                         inertia=list(map(finite,inertia)),masks=masks,
                         friction=list(map(finite,sorted(set(friction)))),issues=notes))

    for i in range(m.nflex):
        a,n = int(m.flex_nodeadr[i]),int(m.flex_nodenum[i])
        ids = set(map(int,m.flex_nodebodyid[a:a+n]))
        if not n:
            a,n = int(m.flex_vertadr[i]),int(m.flex_vertnum[i])
            ids = set(map(int,m.flex_vertbodyid[a:a+n]))
        ids.discard(0)
        nodes.update(ids)
        mask = [int(m.flex_contype[i]),int(m.flex_conaffinity[i])]
        record(mj.mj_id2name(m,mj.mjtObj.mjOBJ_FLEX,i) or f"flex_{i}", "柔体",
               float(sum(m.body_mass[j] for j in ids)),[],[mask] if any(mask) else [],
               [float(m.flex_friction[i,0])])

    for i in range(m.nbody):
        if i in nodes:
            continue
        a,n = int(m.body_geomadr[i]),int(m.body_geomnum[i])
        moving = bool(m.body_dofnum[i])
        if not n and not moving:
            continue
        coll = [g for g in range(a,a+n) if m.geom_contype[g] or m.geom_conaffinity[g]]
        mass = float(m.body_mass[i]) if moving or m.body_mass[i] else None
        density = None
        if moving and n==1:
            x,y,z = m.geom_size[a]
            volumes = {mj.mjtGeom.mjGEOM_BOX:8*x*y*z, mj.mjtGeom.mjGEOM_SPHERE:4*math.pi*x**3/3,
                       mj.mjtGeom.mjGEOM_CYLINDER:2*math.pi*x*x*y,
                       mj.mjtGeom.mjGEOM_CAPSULE:2*math.pi*x*x*y+4*math.pi*x**3/3}
            volume = volumes.get(m.geom_type[a])
            if volume:
                density = float(mass/volume)
        record(m.body(i).name or f"body_{i}", "固定" if m.body_weldid[i]==0 else "刚体",
               mass,m.body_inertia[i].tolist() if moving else [],
               [[int(m.geom_contype[g]),int(m.geom_conaffinity[g])] for g in coll],
               [float(m.geom_friction[g,0]) for g in coll],density)

    data = mj.MjData(m)
    mj.mj_forward(m,data)
    valid = np.isfinite(data.qacc).all() and not any(w.number for w in data.warning)
    return rows, bool(valid)


def scan():
    import mujoco as mj
    import numpy as np
    src = str(ROOT/"src")
    if src not in sys.path:
        sys.path.insert(0,src)
    from pickplace.scene import load_model
    from pickplace.bin_scene import build_bin_model, sample_objects, EpisodeConfig
    from pickplace.soft_grasp import build_soft_model
    builders = {"pick_place_scene.xml":load_model, "soft_scene.xml":build_soft_model,
                "bin_scene.xml":lambda:build_bin_model(sample_objects(np.random.default_rng(0),EpisodeConfig()))}
    assets = ROOT/"assets"
    files = list(TITLES)+sorted(p.relative_to(assets).as_posix() for p in assets.rglob("*.xml")
                               if p.relative_to(assets).as_posix() not in TITLES and p.resolve().is_relative_to(assets))
    reports = []
    for key in files:
        report = dict(file=key,title=TITLES.get(key,Path(key).stem),rows=[],issues=[],raw=False,status="失败")
        reports.append(report)
        try:
            model = mj.MjModel.from_xml_path(str(assets/key))
            report["raw"] = True
        except (ValueError,OSError,RuntimeError) as exc:
            note = "请核对引用文件与引擎版本"
            if "integrator" in str(exc) and key=="soft_scene.xml":
                note = "原积分器与柔体不兼容，项目加载时切换为 Euler"
            report["issues"].append("原始 XML 编译失败 · "+note)
            if key not in builders:
                continue
        try:
            if key in builders:
                model = builders[key]()
            rows,valid = inspect_model(model)
            report.update(rows=rows,meshes=model.nmesh,joints=model.njnt,actuators=model.nu)
            if not valid:
                report["issues"].append("初始动力学异常，检查接触和初始姿态")
            else:
                report["status"] = "需复核" if report["issues"] or any(r["issues"] for r in rows) else "通过"
        except (ValueError,OSError,RuntimeError,KeyError,IndexError):
            report["issues"].append("运行模型检查失败，请核对物理参数与依赖")
    return dict(version=mj.__version__,reports=reports)
