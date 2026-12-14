import json
import unittest
import mujoco
import simready


class AssetChecks(unittest.TestCase):
    def test_project(self):
        result = simready.scan()
        json.dumps(result,allow_nan=False)
        reports = {r['file']:r for r in result['reports']}
        for key in simready.TITLES:
            self.assertNotEqual(reports[key]['status'],'失败')
        cube = next(r for r in reports['pick_place_scene.xml']['rows'] if r['name']=='cube_red')
        self.assertAlmostEqual(cube['mass'],.05)
        self.assertAlmostEqual(cube['density'],781.25)
        sponge = next(r for r in reports['soft_scene.xml']['rows'] if r['kind']=='柔体')
        self.assertAlmostEqual(sponge['mass'],.04)

    def test_collision_disabled(self):
        model = mujoco.MjModel.from_xml_string('<mujoco><worldbody><body><freejoint/><geom type="sphere" size=".1" contype="0" conaffinity="0"/></body></worldbody></mujoco>')
        rows,_ = simready.inspect_model(model)
        self.assertIn("碰撞",rows[0]["issues"][0])

    def test_friction(self):
        model = mujoco.MjModel.from_xml_string('<mujoco><worldbody><geom type="sphere" size=".1" friction="0"/></worldbody></mujoco>')
        rows,_ = simready.inspect_model(model)
        self.assertIn("摩擦",rows[0]["issues"][0])
