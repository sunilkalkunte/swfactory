import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

from helpers import ROOT


class Build(unittest.TestCase):
    def test_plugin_is_up_to_date(self):
        done = subprocess.run([sys.executable, str(ROOT / "build.py"), "--check"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_every_hook_script_exists(self):
        hooks = json.loads((ROOT / "plugin" / "hooks" / "hooks.json").read_text())["hooks"]
        for groups in hooks.values():
            for group in groups:
                for hook in group["hooks"]:
                    wrapper, script = re.fullmatch(r'sh "(.+)" (\S+)', hook["command"]).groups()
                    wrapper = Path(wrapper.replace("${CLAUDE_PLUGIN_ROOT}", str(ROOT / "plugin")))
                    for path in (wrapper, wrapper.parent / script):
                        with self.subTest(path=path):
                            self.assertTrue(path.is_file())


    def test_the_marketplace_points_at_the_built_plugin(self):
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
        plugin = json.loads((ROOT / "plugin" / ".claude-plugin" / "plugin.json").read_text())
        [entry] = market["plugins"]
        self.assertEqual((entry["name"], ROOT / entry["source"]), (plugin["name"], ROOT / "plugin"))


if __name__ == "__main__":
    unittest.main()
