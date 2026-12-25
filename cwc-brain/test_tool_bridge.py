import unittest
from unittest.mock import patch
import tool_bridge

class BridgeValidationTests(unittest.TestCase):
    def test_rejects_unknown_operation_without_database(self):
        with self.assertRaisesRegex(tool_bridge.BridgeError,"operation_not_allowed"):
            tool_bridge.submit({"project_id":"p","operation":"shell.exec","arguments":{"project_id":"p"}})
    def test_rejects_cross_project(self):
        with self.assertRaisesRegex(tool_bridge.BridgeError,"project_mismatch"):
            tool_bridge.submit({"project_id":"p","operation":"cwc.file_list","arguments":{"project_id":"other"}})
    def test_rejects_secrets(self):
        with self.assertRaisesRegex(tool_bridge.BridgeError,"path_not_allowed"):
            tool_bridge.submit({"project_id":"p","operation":"cwc.file_read","arguments":{"project_id":"p","path":".env"}})
    def test_rejects_write_operation(self):
        with self.assertRaisesRegex(tool_bridge.BridgeError,"operation_not_allowed"):
            tool_bridge.submit({"project_id":"p","operation":"cwc.file_upsert","arguments":{"project_id":"p"}})

if __name__=="__main__": unittest.main()
