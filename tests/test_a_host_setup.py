import json,tempfile,unittest
from pathlib import Path
import yaml
from install_a_host import setup_a
class AHostSetupTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.workspace=Path(self.tmp.name).resolve()
    def tearDown(self):self.tmp.cleanup()
    def test_dsh_project_profile_and_skill(self):
        w=self.workspace
        result=setup_a(w,"dsh",True)
        d=json.loads(Path(result["config_file"]).read_text())
        self.assertEqual(d["serverName"],"stabschef_full")
        self.assertEqual(d["args"][-2:],["--host","dsh"])
        patch=yaml.safe_load(Path(result["patch_file"]).read_text())
        self.assertEqual(patch[0]["insert"][0]["config"],d)
        self.assertTrue(Path(result["launcher"]).is_file())
        self.assertIn("0.3.8",Path(result["skill"]).read_text())
    def test_opencode_v2_preserves_existing(self):
        w=self.workspace;p=w/"opencode.json"
        old={"mcp":{"servers":{"existing":{"type":"local","command":["example"]}}},"other":"kept"}
        p.write_text(json.dumps(old))
        r=setup_a(w,"opencode",True)
        actual=json.loads(p.read_text())
        self.assertEqual(actual["mcp"]["servers"]["existing"],old["mcp"]["servers"]["existing"])
        self.assertEqual(actual["other"],"kept")
        self.assertEqual(actual["mcp"]["servers"]["stabschef_full"]["command"][-2:],["--host","opencode"])
        self.assertTrue(Path(r["skill"]).exists())
    def test_opencode_jsonc_not_overwritten(self):
        p=self.workspace/"opencode.jsonc";raw=b'{\n // custom comment\n "mcp": {}\n}'
        p.write_bytes(raw)
        r=setup_a(self.workspace,"opencode",True)
        self.assertEqual(p.read_bytes(),raw)
        self.assertTrue(Path(r["config_file"]).exists())
if __name__=="__main__":unittest.main()
