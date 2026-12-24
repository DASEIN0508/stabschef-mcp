import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from stabschef.cli_path import diagnose,repair
from stabschef.util import write_json
class CLIPathTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.workspace=Path(self.tmp.name).resolve()
        self.p=self.workspace/".stabschef"/"providers.json";self.p.parent.mkdir()
        self.old=r"C:\Program Files\WindowsApps\OpenAI.Codex_26.1215.8310.0_x64__example\codex.exe"
        self.new=str(self.workspace/"current"/"codex.exe")
        self.data={"codex":{"command":self.old,"model":"deepseek-flash","allow_write":True,"timeout_s":None},
                   "dsh":{"command":"dsh","label":"custom"}}
        write_json(self.p,self.data)
    def tearDown(self):self.tmp.cleanup()
    def which(self,value):
        return self.new if value=="codex" else None
    def test_stale_path_diagnose_and_explicit_repair(self):
        raw=self.p.read_bytes()
        with patch("shutil.which",side_effect=self.which):
            d=diagnose(self.workspace,"codex")
            self.assertEqual(d["state"],"stale_pin")
            self.assertTrue(d["repair_available"])
            self.assertIsNone(d["resolved_command"])
            self.assertEqual(repair(self.workspace,"codex")["path_candidate"],self.new)
            self.assertEqual(self.p.read_bytes(),raw)
            with self.assertRaises(ValueError):repair(self.workspace,"codex",True,self.old,"wrong")
            self.assertEqual(self.p.read_bytes(),raw)
            r=repair(self.workspace,"codex",True,self.old,self.new)
            self.assertTrue(r["repaired"])
            self.assertEqual(r["resolved_command"],[self.new])
            self.assertEqual(Path(r["backup_path"]).read_bytes(),raw)
            expect=json.loads(raw);expect["codex"]["command"]="codex"
            self.assertEqual(json.loads(self.p.read_text()),expect)
            self.assertEqual(diagnose(self.workspace,"codex")["state"],"ready")
    def test_no_candidate_no_rewrite(self):
        raw=self.p.read_bytes()
        with patch("shutil.which",return_value=None):
            d=diagnose(self.workspace,"codex")
            self.assertEqual(d["state"],"stale_no_candidate")
            with self.assertRaises(ValueError):repair(self.workspace,"codex",True,self.old,"whatever")
        self.assertEqual(self.p.read_bytes(),raw)
    def test_custom_command_not_silently_replaced(self):
        self.data["codex"]["command"]=[self.old,"some.js"]
        write_json(self.p,self.data);raw=self.p.read_bytes()
        with patch("shutil.which",side_effect=self.which):
            self.assertFalse(diagnose(self.workspace,"codex")["repair_available"])
            self.assertEqual(self.p.read_bytes(),raw)
if __name__=="__main__":unittest.main()
