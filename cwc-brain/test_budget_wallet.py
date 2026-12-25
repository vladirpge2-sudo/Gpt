import unittest, os, json
from unittest.mock import patch
import budget_wallet as w
class BudgetTests(unittest.TestCase):
    def test_missing_grant_fails_closed(self):
        with patch.dict(os.environ,{},clear=True):
            with self.assertRaises(w.BudgetUnavailable):w.config()
    def test_config_valid(self):
        with patch.dict(os.environ,{"CWC_BUDGET_GRANT":json.dumps({"id":"approved-001","usd_limit":"0.10"}),"CWC_MAX_INPUT_USD_PER_M":"10","CWC_MAX_OUTPUT_USD_PER_M":"50"}):
            self.assertEqual(str(w.config()[1]),"0.10")
    def test_missing_rates_fails_closed(self):
        with patch.dict(os.environ,{"CWC_BUDGET_GRANT":'{"id":"approved-001","usd_limit":"0.10"}'},clear=True):
            with self.assertRaises(w.BudgetUnavailable):w.config()
    def test_nonfinite_rates_and_grants_fail_closed(self):
        for rate in ("NaN", "Infinity", "-1", "0"):
            with self.subTest(rate=rate), patch.dict(os.environ,{"CWC_BUDGET_GRANT":json.dumps({"id":"approved-001","usd_limit":"0.10"}),"CWC_MAX_INPUT_USD_PER_M":rate,"CWC_MAX_OUTPUT_USD_PER_M":"50"},clear=True):
                with self.assertRaises(w.BudgetUnavailable): w.config()
        for limit in ("NaN", "Infinity", "-1", "101"):
            with self.subTest(limit=limit), patch.dict(os.environ,{"CWC_BUDGET_GRANT":json.dumps({"id":"approved-001","usd_limit":limit}),"CWC_MAX_INPUT_USD_PER_M":"10","CWC_MAX_OUTPUT_USD_PER_M":"50"},clear=True):
                with self.assertRaises(w.BudgetUnavailable): w.config()
    def test_negative_token_bound_fails_closed(self):
        with patch.dict(os.environ,{"CWC_BUDGET_GRANT":json.dumps({"id":"approved-001","usd_limit":"0.10"}),"CWC_MAX_INPUT_USD_PER_M":"10","CWC_MAX_OUTPUT_USD_PER_M":"50"},clear=True):
            with self.assertRaises(w.BudgetUnavailable): w.reserve("negative",-1,1200)
    def test_no_database_fails_closed(self):
        with patch.dict(os.environ,{"CWC_BUDGET_GRANT":'{"id":"approved-001","usd_limit":"0.10"}',"CWC_MAX_INPUT_USD_PER_M":"10","CWC_MAX_OUTPUT_USD_PER_M":"50"},clear=True):
            with self.assertRaises(w.BudgetUnavailable):w.reserve("test",100,100)
if __name__=="__main__":unittest.main()
