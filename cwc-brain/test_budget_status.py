"""Offline tests for the authenticated read-only MCP budget endpoint."""
import json, os, unittest
from unittest.mock import patch
import server
import budget_wallet

class BudgetStatusTests(unittest.TestCase):
    def call(self):
        return server.Handler.mcp(None, {"jsonrpc":"2.0","id":7,"method":"tools/call","params":{"name":"budget_status","arguments":{}}})

    def test_registered_as_read_only(self):
        result=server.Handler.mcp(None, {"jsonrpc":"2.0","id":7,"method":"tools/list"})
        item=next(x for x in result["result"]["tools"] if x["name"]=="budget_status")
        self.assertTrue(item["annotations"]["readOnlyHint"])
        self.assertEqual(item["inputSchema"]["additionalProperties"],False)

    def test_balance_read_only_and_enabled(self):
        with patch.object(budget_wallet,"status",return_value={"limit_usd":"0.10","reserved_and_spent_usd":"0.03","available_usd":"0.07"}), patch.dict(os.environ,{"CWC_PAID_CALLS_ENABLED":"1","CWC_BRAIN_ENABLED":"1"}):
            result=self.call()["result"]
        self.assertFalse(result["isError"])
        payload=json.loads(result["content"][0]["text"])
        self.assertEqual(payload["available_usd"],"0.07")
        self.assertTrue(payload["available_for_paid_calls"])

    def test_disabled_calls_do_not_show_available(self):
        with patch.object(budget_wallet,"status",return_value={"limit_usd":"0.10","reserved_and_spent_usd":"0","available_usd":"0.10"}),patch.dict(os.environ,{"CWC_PAID_CALLS_ENABLED":"0","CWC_BRAIN_ENABLED":"1"}):
            payload=json.loads(self.call()["result"]["content"][0]["text"])
        self.assertFalse(payload["available_for_paid_calls"])

    def test_unavailable_fails_closed(self):
        with patch.object(budget_wallet,"status",side_effect=budget_wallet.BudgetUnavailable("budget_storage_unavailable")):
            result=self.call()["result"]
        self.assertTrue(result["isError"])
        payload=json.loads(result["content"][0]["text"])
        self.assertFalse(payload["available_for_paid_calls"])
        self.assertEqual(payload["error"],"budget_storage_unavailable")

if __name__=="__main__": unittest.main()
