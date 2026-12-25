"""Regression checks for Vladir instruction wiring; no paid model calls."""
import ast
import pathlib
import unittest

ROOT = pathlib.Path(__file__).parent

class VladirPersonalityTests(unittest.TestCase):
    def test_instructions_are_nonempty_and_contain_core_rules(self):
        namespace = {}
        exec(compile((ROOT / "personality.py").read_text(), "personality.py", "exec"), namespace)
        instructions = namespace["VLADIR_INSTRUCTIONS"]
        for phrase in ("Vladir", "português brasileiro", "sem autorização específica", "REALMENTE concluído"):
            self.assertIn(phrase, instructions)

    def test_responses_request_includes_instructions(self):
        tree = ast.parse((ROOT / "server.py").read_text())
        f = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "context_request")
        self.assertTrue(any(isinstance(node, ast.Dict) and any(isinstance(k, ast.Constant) and k.value == "instructions" for k in node.keys) for node in ast.walk(f)))

if __name__ == "__main__":
    unittest.main()
