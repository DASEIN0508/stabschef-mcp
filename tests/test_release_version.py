"""Both installed entry points report the package version consistently."""
import json,subprocess,sys,unittest
from stabschef import __version__
from stabschef.full_mcp import FullServer
from stabschef.mcp_server import McpServer
class ReleaseVersionTest(unittest.TestCase):
    def test_servers_and_cli_share_package_version(self):
        for module,server in [("stabschef.mcp_server",McpServer()),("stabschef.full_mcp",FullServer())]:
            out=subprocess.check_output([sys.executable,"-m",module,"--version"],text=True).strip()
            self.assertEqual(out,__version__)
            msg={"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"release-fixture","version":"1"}}}
            self.assertEqual(server.handle_message(msg)["result"]["serverInfo"]["version"],__version__)
