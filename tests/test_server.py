"""待ち受け（待機画面 → 本体への引き継ぎ）を実際のソケットで確かめる"""
import json
import time
import unittest
import urllib.request

import app as app_module
import launch_guard
from server import AppServer, BootApp, Handover


class 待ち受け(unittest.TestCase):
    def test_待機画面のあいだはreadyがfalse_引き継いだらtrue(self):
        port = launch_guard.pick_port()
        boot = BootApp(port, "tok")
        handover = Handover(boot)
        srv = AppServer(handover, "127.0.0.1", port)
        srv.run_in_background()
        try:
            health = launch_guard.probe_health(port)
            self.assertFalse(health["ready"])
            page = launch_guard.local_request(f"http://127.0.0.1:{port}/", timeout=3).read().decode("utf-8")
            self.assertIn("起動中", page)

            handover.install(app_module.create_app(token="tok", port=port, started_at=time.time()))
            self.assertTrue(launch_guard.probe_health(port)["ready"])
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/state", headers={"X-Tool-Token": "tok"})
            with launch_guard.local_request(req.full_url, timeout=3, headers={"X-Tool-Token": "tok"}) as res:
                self.assertIn("settings", json.loads(res.read().decode("utf-8")))
        finally:
            srv.stop()
        self.assertIsNone(launch_guard.probe_health(port, timeout=0.5))


if __name__ == "__main__":
    unittest.main()
