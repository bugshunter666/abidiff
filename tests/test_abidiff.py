import json
import os
import tempfile
import unittest

from abidiff.core import (
    AbiError,
    diff_abis,
    load_abi,
    load_abi_file,
    signature,
)
from abidiff.cli import main

HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLES = os.path.join(os.path.dirname(HERE), "examples")


def fn(name, inputs=(), outputs=(), state_mutability="nonpayable"):
    return {
        "type": "function",
        "name": name,
        "stateMutability": state_mutability,
        "inputs": [{"name": n, "type": t} for n, t in inputs],
        "outputs": [{"name": "", "type": t} for t in outputs],
    }


def ev(name, inputs=()):
    return {
        "type": "event",
        "name": name,
        "inputs": [{"name": n, "type": t, "indexed": i} for n, t, i in inputs],
    }


def kinds(diff):
    return [change.kind for change in diff.changes]


class SignatureTests(unittest.TestCase):
    def test_simple_signature(self):
        self.assertEqual(signature(fn("transfer", [("to", "address"), ("amount", "uint256")])), "transfer(address,uint256)")

    def test_tuple_is_expanded(self):
        entry = fn("fill", [("order", "tuple")])
        entry["inputs"][0]["components"] = [
            {"name": "maker", "type": "address"},
            {"name": "amount", "type": "uint256"},
        ]
        self.assertEqual(signature(entry), "fill((address,uint256))")

    def test_tuple_array_keeps_the_suffix(self):
        entry = fn("fill", [("orders", "tuple[]")])
        entry["inputs"][0]["components"] = [{"name": "maker", "type": "address"}]
        self.assertEqual(signature(entry), "fill((address)[])")


class FunctionDiffTests(unittest.TestCase):
    def test_removed_function_is_breaking(self):
        diff = diff_abis([fn("a")], [])
        self.assertEqual(kinds(diff), ["function-removed"])
        self.assertTrue(diff.is_breaking)

    def test_added_function_is_not_breaking(self):
        diff = diff_abis([], [fn("a")])
        self.assertEqual(kinds(diff), ["function-added"])
        self.assertFalse(diff.is_breaking)

    def test_payable_removed_is_breaking(self):
        diff = diff_abis([fn("deposit", state_mutability="payable")], [fn("deposit")])
        self.assertEqual(kinds(diff), ["mutability-changed"])
        self.assertTrue(diff.is_breaking)

    def test_payable_added_is_not_breaking(self):
        diff = diff_abis([fn("deposit")], [fn("deposit", state_mutability="payable")])
        self.assertFalse(diff.is_breaking)

    def test_nonpayable_to_view_is_breaking(self):
        diff = diff_abis([fn("total")], [fn("total", state_mutability="view")])
        self.assertTrue(diff.is_breaking)

    def test_view_to_pure_is_not_breaking(self):
        diff = diff_abis(
            [fn("total", state_mutability="view")],
            [fn("total", state_mutability="pure")],
        )
        self.assertFalse(diff.is_breaking)

    def test_outputs_changed_is_breaking(self):
        diff = diff_abis(
            [fn("price", outputs=["uint256"], state_mutability="view")],
            [fn("price", outputs=["uint128"], state_mutability="view")],
        )
        self.assertEqual(kinds(diff), ["outputs-changed"])
        self.assertTrue(diff.is_breaking)

    def test_input_type_change_is_a_removal_and_an_addition(self):
        diff = diff_abis(
            [fn("set", [("value", "uint256")])],
            [fn("set", [("value", "uint128")])],
        )
        self.assertEqual(sorted(kinds(diff)), ["function-added", "function-removed"])

    def test_input_names_changed_is_not_breaking(self):
        diff = diff_abis(
            [fn("balanceOf", [("owner", "address")], state_mutability="view")],
            [fn("balanceOf", [("account", "address")], state_mutability="view")],
        )
        self.assertEqual(kinds(diff), ["input-names-changed"])
        self.assertFalse(diff.is_breaking)

    def test_duplicate_signature_is_rejected(self):
        with self.assertRaises(AbiError):
            diff_abis([fn("a"), fn("a")], [])


class EventDiffTests(unittest.TestCase):
    def test_removed_event_is_breaking(self):
        diff = diff_abis([ev("Paused", [("account", "address", True)])], [])
        self.assertEqual(kinds(diff), ["event-removed"])
        self.assertTrue(diff.is_breaking)

    def test_added_event_is_not_breaking(self):
        diff = diff_abis([], [ev("Paused", [("account", "address", True)])])
        self.assertEqual(kinds(diff), ["event-added"])
        self.assertFalse(diff.is_breaking)

    def test_indexing_change_is_breaking(self):
        diff = diff_abis(
            [ev("Withdrawn", [("owner", "address", True)])],
            [ev("Withdrawn", [("owner", "address", False)])],
        )
        self.assertEqual(kinds(diff), ["event-indexing-changed"])
        self.assertTrue(diff.is_breaking)


class SingleEntryTests(unittest.TestCase):
    def test_constructor_inputs_changed_is_breaking(self):
        old = [{"type": "constructor", "inputs": [{"name": "owner", "type": "address"}]}]
        new = [
            {
                "type": "constructor",
                "inputs": [
                    {"name": "owner", "type": "address"},
                    {"name": "treasury", "type": "address"},
                ],
            }
        ]
        diff = diff_abis(old, new)
        self.assertEqual(kinds(diff), ["constructor-inputs-changed"])
        self.assertTrue(diff.is_breaking)

    def test_receive_added_is_not_breaking(self):
        diff = diff_abis([], [{"type": "receive", "stateMutability": "payable"}])
        self.assertEqual(kinds(diff), ["receive-added"])
        self.assertFalse(diff.is_breaking)

    def test_fallback_removed_is_breaking(self):
        diff = diff_abis([{"type": "fallback", "stateMutability": "payable"}], [])
        self.assertEqual(kinds(diff), ["fallback-removed"])
        self.assertTrue(diff.is_breaking)


class LoadTests(unittest.TestCase):
    def test_artifact_object_is_accepted(self):
        self.assertEqual(load_abi({"abi": [fn("a")]}), [fn("a")])

    def test_object_without_abi_is_rejected(self):
        with self.assertRaises(AbiError):
            load_abi({"contractName": "Vault"})

    def test_entry_without_type_is_rejected(self):
        with self.assertRaises(AbiError):
            load_abi([{"name": "a"}])

    def test_missing_file_raises_oserror(self):
        with self.assertRaises(OSError):
            load_abi_file(os.path.join(EXAMPLES, "does-not-exist.json"))


class CliTests(unittest.TestCase):
    def write(self, payload):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        with handle as stream:
            json.dump(payload, stream)
        self.addCleanup(os.unlink, handle.name)
        return handle.name

    def test_no_changes_exits_zero(self):
        path = self.write([fn("a")])
        self.assertEqual(main([path, path]), 0)

    def test_differences_exit_one_by_default(self):
        old = self.write([fn("a")])
        new = self.write([fn("a"), fn("b")])
        self.assertEqual(main([old, new]), 1)

    def test_fail_on_breaking_ignores_non_breaking_differences(self):
        old = self.write([fn("a")])
        new = self.write([fn("a"), fn("b")])
        self.assertEqual(main(["--fail-on-breaking", old, new]), 0)

    def test_fail_on_breaking_exits_one_on_breaking_difference(self):
        old = self.write([fn("a")])
        new = self.write([])
        self.assertEqual(main(["--fail-on-breaking", old, new]), 1)

    def test_missing_file_exits_two(self):
        path = self.write([fn("a")])
        self.assertEqual(main([path, os.path.join(EXAMPLES, "nope.json")]), 2)

    def test_invalid_abi_exits_two(self):
        path = self.write([fn("a")])
        broken = self.write({"contractName": "Vault"})
        self.assertEqual(main([path, broken]), 2)


class ExampleTests(unittest.TestCase):
    def test_vault_example_counts(self):
        old = load_abi_file(os.path.join(EXAMPLES, "vault-old.json"))
        new = load_abi_file(os.path.join(EXAMPLES, "vault-new.json"))
        diff = diff_abis(old, new)
        self.assertEqual(len(diff.breaking), 4)
        self.assertEqual(len(diff.non_breaking), 4)


if __name__ == "__main__":
    unittest.main()
