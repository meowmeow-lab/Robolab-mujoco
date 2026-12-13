"""WebGL geometry is static. Only world-space body transforms change per tick."""
import json
import struct
from functools import lru_cache


def encode_model(model):
    import numpy as np
    import mujoco as mj

    geoms, buffers = [], []
    for i in range(model.ngeom):
        if model.geom_group[i] == 3:  # Panda collision proxies
            continue
        mat = model.geom_matid[i]
        rgba = model.mat_rgba[mat] if mat >= 0 else model.geom_rgba[i]
        geom = dict(body=int(model.geom_bodyid[i]), position=model.geom_pos[i].tolist(),
                    rotation=model.geom_quat[i].tolist(), color=rgba.tolist(),
                    size=model.geom_size[i].tolist())
        kind = model.geom_type[i]
        if kind == mj.mjtGeom.mjGEOM_MESH:
            mesh = model.geom_dataid[i]
            start = model.mesh_faceadr[mesh]
            faces = slice(start, start + model.mesh_facenum[mesh])
            vertices = model.mesh_vert[model.mesh_vertadr[mesh] + model.mesh_face[faces]]
            normals = model.mesh_normal[model.mesh_normaladr[mesh] + model.mesh_facenormal[faces]]
            geom.update(kind="mesh", count=int(vertices.size))
            buffers.extend([vertices.astype("<f4").tobytes(), normals.astype("<f4").tobytes()])
        elif kind == mj.mjtGeom.mjGEOM_BOX:
            geom.update(kind="box")
        elif kind == mj.mjtGeom.mjGEOM_PLANE:
            geom.update(kind="plane")
        else:
            raise ValueError("Unsupported visual geometry: "+str(kind))
        geoms.append(geom)
    header = json.dumps(dict(bodies=[model.body(i).name for i in range(model.nbody)],
                             geoms=geoms)).encode()
    header += b" " * (-len(header) % 4)
    return b"".join([struct.pack("<I", len(header)), header, *buffers])


@lru_cache(maxsize=1)
def scene_bytes():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
    from pickplace.scene import load_model
    return encode_model(load_model())


def pose(env):
    import numpy as np
    data = env.data
    return dict(pose=np.column_stack((data.xpos, data.xquat)).round(7).tolist(),
                points=data.contact.pos.round(6).tolist(),
                joints=np.degrees(data.qpos[env.h.arm_qpos_adr]).round(2).tolist())
