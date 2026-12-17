# -*- coding: utf-8 -*-
"""离线自检：不需要模拟器，验证轨迹生成、接驳、围栏校验、HAL 补丁逻辑。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "native"))

import xbd_config          # noqa: E402
import gen_track           # noqa: E402
import stitch_start        # noqa: E402
import fence_check         # noqa: E402
from patch_multihal import patch_bytes  # noqa: E402


class TestRoute(unittest.TestCase):
    def setUp(self):
        self.cfg = xbd_config.load()
        self.poly = xbd_config.fence_polygon(self.cfg)
        self.start = xbd_config.start_point(self.cfg)

    def _make_route(self, dist=7000.0, pace=366.0):
        # 生成 7000m 底稿再接驳：接驳会从最近点开始截断，最终约 2802m
        base, _ = gen_track.build(dist, pace, 1.2, 1.2, 0.3, 85.0, 33.0,
                                  self.poly, verbose=False)
        pts, gap, _ = stitch_start.stitch(base, self.start, 1.2, pace, target_dist=2802.0)
        return {"meta": {}, "points": pts}

    def test_route_passes_validation(self):
        route = self._make_route()
        ok, errors = fence_check.validate(route, self.cfg)
        self.assertTrue(ok, errors)
        pts = route["points"]
        self.assertGreater(len(pts), 2000)
        self.assertEqual(self._round(pts[0]["lat"]), self._round(self.start[0]))
        self.assertEqual(self._round(pts[0]["lng"]), self._round(self.start[1]))

    def test_route_stats(self):
        route = self._make_route()
        pts = route["points"]
        total = pts[-1]["distance"]
        dur = pts[-1]["t"]
        self.assertAlmostEqual(total, 2802, delta=10)
        pace = dur / total * 1000
        self.assertGreater(pace, 300)
        self.assertLess(pace, 450)

    def test_out_of_fence_detected(self):
        route = self._make_route(2500.0)
        route["points"][10]["lat"] = 21.10
        ok, errors = fence_check.validate(route, self.cfg)
        self.assertFalse(ok)
        self.assertTrue(any("越界" in e for e in errors))

    @staticmethod
    def _round(x):
        return round(x, 6)


class TestPatch(unittest.TestCase):
    def test_equal_length_replace(self):
        fake = b"\x00libfmq.so\x00other"
        out, n = patch_bytes(fake, "libfmq.so", "libhoo.so")
        self.assertEqual(n, 1)
        self.assertEqual(len(fake), len(out))
        self.assertEqual(out, b"\x00libhoo.so\x00other")

    def test_padding_with_nul(self):
        out, n = patch_bytes(b"libfmq.so\x00", "libfmq.so", "libhoo.so")
        self.assertEqual(n, 1)
        self.assertIn(b"libhoo.so\x00", out)

    def test_name_too_long(self):
        with self.assertRaises(ValueError):
            patch_bytes(b"libfmq.so\x00", "libfmq.so", "libhook.soX")


if __name__ == "__main__":
    unittest.main(verbosity=2)
