"""Compare two contract ABIs and classify the differences.

The point of this module is the question an upgrade asks: if a client,
a keeper bot or a front end was written against the old ABI, what breaks
when the new one ships?

Everything here works on the ABI JSON alone. It reads no bytecode and
makes no claim about storage layout, which an ABI cannot show.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

ENTRY_FUNCTION = "function"
ENTRY_EVENT = "event"
ENTRY_CONSTRUCTOR = "constructor"
ENTRY_FALLBACK = "fallback"
ENTRY_RECEIVE = "receive"

MUTABILITY_FIELDS = ("stateMutability", "constant", "payable")


class AbiError(ValueError):
    """Raised when the input is not an ABI this tool can read."""


def load_abi(data: Any) -> List[Dict[str, Any]]:
    """Accept a bare ABI list, or an object that carries one under "abi"."""
    if isinstance(data, dict):
        if "abi" not in data:
            raise AbiError('expected an ABI list, or an object with an "abi" key')
        data = data["abi"]
    if not isinstance(data, list):
        raise AbiError("expected an ABI list")
    entries: List[Dict[str, Any]] = []
    for index, entry in enumerate(data):
        if not isinstance(entry, dict):
            raise AbiError(f"entry {index} is not an object")
        if "type" not in entry:
            raise AbiError(f'entry {index} has no "type"')
        entries.append(entry)
    return entries


def load_abi_file(path: str) -> List[Dict[str, Any]]:
    with open(path, "r", encoding="utf-8") as handle:
        try:
            data = json.load(handle)
        except json.JSONDecodeError as exc:
            raise AbiError(f"{path} is not valid JSON: {exc}") from exc
    return load_abi(data)


def canonical_type(param: Dict[str, Any]) -> str:
    """Turn one ABI parameter into the type string Solidity uses in a signature."""
    if not isinstance(param, dict) or "type" not in param:
        raise AbiError("parameter without a type")
    type_name = param["type"]
    if type_name.startswith("tuple"):
        components = param.get("components")
        if not isinstance(components, list):
            raise AbiError("tuple parameter without components")
        inner = ",".join(canonical_type(component) for component in components)
        return f"({inner}){type_name[len('tuple'):]}"
    return type_name


def signature(entry: Dict[str, Any]) -> str:
    """The canonical signature: name(type1,type2,...)."""
    name = entry.get("name", "")
    inputs = entry.get("inputs") or []
    return f"{name}({','.join(canonical_type(param) for param in inputs)})"


def _mutability(entry: Dict[str, Any]) -> str:
    """Normalise the three ways an ABI can describe mutability."""
    if "stateMutability" in entry:
        return entry["stateMutability"]
    if entry.get("payable"):
        return "payable"
    if entry.get("constant"):
        return "view"
    return "nonpayable"


def _outputs(entry: Dict[str, Any]) -> Tuple[str, ...]:
    return tuple(canonical_type(param) for param in entry.get("outputs") or [])


@dataclass(frozen=True)
class Change:
    """One difference between the two ABIs."""

    kind: str
    breaking: bool
    entry_type: str
    signature: str
    detail: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "breaking": self.breaking,
            "entryType": self.entry_type,
            "signature": self.signature,
            "detail": self.detail,
        }


@dataclass
class Diff:
    """The full result of comparing two ABIs."""

    changes: List[Change] = field(default_factory=list)

    @property
    def breaking(self) -> List[Change]:
        return [change for change in self.changes if change.breaking]

    @property
    def non_breaking(self) -> List[Change]:
        return [change for change in self.changes if not change.breaking]

    @property
    def is_breaking(self) -> bool:
        return bool(self.breaking)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "breakingCount": len(self.breaking),
            "nonBreakingCount": len(self.non_breaking),
            "breaking": [change.as_dict() for change in self.breaking],
            "nonBreaking": [change.as_dict() for change in self.non_breaking],
        }


def _group(entries: Iterable[Dict[str, Any]], entry_type: str) -> Dict[str, Dict[str, Any]]:
    grouped: Dict[str, Dict[str, Any]] = {}
    for entry in entries:
        if entry.get("type") != entry_type:
            continue
        key = signature(entry)
        if key in grouped:
            raise AbiError(f"duplicate {entry_type} signature {key}")
        grouped[key] = entry
    return grouped


def _diff_functions(old: Dict[str, Dict[str, Any]], new: Dict[str, Dict[str, Any]]) -> List[Change]:
    changes: List[Change] = []
    for key in sorted(set(old) - set(new)):
        changes.append(
            Change(
                kind="function-removed",
                breaking=True,
                entry_type=ENTRY_FUNCTION,
                signature=key,
                detail="callers of this function will revert or fail to encode the call",
            )
        )
    for key in sorted(set(new) - set(old)):
        changes.append(
            Change(
                kind="function-added",
                breaking=False,
                entry_type=ENTRY_FUNCTION,
                signature=key,
                detail="new callable surface",
            )
        )
    for key in sorted(set(old) & set(new)):
        before, after = old[key], new[key]
        old_mutability, new_mutability = _mutability(before), _mutability(after)
        if old_mutability != new_mutability:
            changes.append(
                Change(
                    kind="mutability-changed",
                    breaking=_mutability_break(before, after),
                    entry_type=ENTRY_FUNCTION,
                    signature=key,
                    detail=f"{old_mutability} -> {new_mutability}",
                )
            )
        old_outputs, new_outputs = _outputs(before), _outputs(after)
        if old_outputs != new_outputs:
            changes.append(
                Change(
                    kind="outputs-changed",
                    breaking=True,
                    entry_type=ENTRY_FUNCTION,
                    signature=key,
                    detail=f"({','.join(old_outputs)}) -> ({','.join(new_outputs)})",
                )
            )
        old_names = [param.get("name", "") for param in before.get("inputs") or []]
        new_names = [param.get("name", "") for param in after.get("inputs") or []]
        if old_names != new_names:
            changes.append(
                Change(
                    kind="input-names-changed",
                    breaking=False,
                    entry_type=ENTRY_FUNCTION,
                    signature=key,
                    detail="names only, the selector is unchanged",
                )
            )
    return changes


def _mutability_break(before: Dict[str, Any], after: Dict[str, Any]) -> bool:
    """Decide whether a mutability change breaks an existing caller.

    - payable -> anything else: breaking, the call now reverts when it sends value.
    - anything else -> payable: not breaking, the selector does not change.
    - view and pure between each other: not breaking, both are read-only calls.
    - anything else: breaking, because the function now does or no longer does
      something its callers were built around.
    """
    old, new = _mutability(before), _mutability(after)
    if old == new:
        return False
    if old == "payable":
        return True
    if new == "payable":
        return False
    if old in ("view", "pure") and new in ("view", "pure"):
        return False
    return True


def _diff_events(old: Dict[str, Dict[str, Any]], new: Dict[str, Dict[str, Any]]) -> List[Change]:
    changes: List[Change] = []
    for key in sorted(set(old) - set(new)):
        changes.append(
            Change(
                kind="event-removed",
                breaking=True,
                entry_type=ENTRY_EVENT,
                signature=key,
                detail="indexers and listeners that filter on this topic stop matching",
            )
        )
    for key in sorted(set(new) - set(old)):
        changes.append(
            Change(
                kind="event-added",
                breaking=False,
                entry_type=ENTRY_EVENT,
                signature=key,
                detail="new topic",
            )
        )
    for key in sorted(set(old) & set(new)):
        old_indexed = [bool(param.get("indexed")) for param in old[key].get("inputs") or []]
        new_indexed = [bool(param.get("indexed")) for param in new[key].get("inputs") or []]
        if old_indexed != new_indexed:
            changes.append(
                Change(
                    kind="event-indexing-changed",
                    breaking=True,
                    entry_type=ENTRY_EVENT,
                    signature=key,
                    detail="the topic hash changes, so existing filters miss it",
                )
            )
    return changes


def _find_single(entries: Iterable[Dict[str, Any]], entry_type: str) -> Optional[Dict[str, Any]]:
    for entry in entries:
        if entry.get("type") == entry_type:
            return entry
    return None


def _diff_single(
    old: Iterable[Dict[str, Any]],
    new: Iterable[Dict[str, Any]],
    entry_type: str,
) -> List[Change]:
    changes: List[Change] = []
    old_entry = _find_single(old, entry_type)
    new_entry = _find_single(new, entry_type)
    if old_entry and not new_entry:
        changes.append(
            Change(
                kind=f"{entry_type}-removed",
                breaking=True,
                entry_type=entry_type,
                signature=entry_type,
                detail=f"the contract no longer declares a {entry_type}",
            )
        )
    elif new_entry and not old_entry:
        changes.append(
            Change(
                kind=f"{entry_type}-added",
                breaking=False,
                entry_type=entry_type,
                signature=entry_type,
                detail=f"the contract now declares a {entry_type}",
            )
        )
    elif old_entry and new_entry:
        old_inputs = tuple(canonical_type(param) for param in old_entry.get("inputs") or [])
        new_inputs = tuple(canonical_type(param) for param in new_entry.get("inputs") or [])
        if old_inputs != new_inputs:
            changes.append(
                Change(
                    kind=f"{entry_type}-inputs-changed",
                    breaking=True,
                    entry_type=entry_type,
                    signature=entry_type,
                    detail=f"({','.join(old_inputs)}) -> ({','.join(new_inputs)})",
                )
            )
        if entry_type == ENTRY_CONSTRUCTOR:
            old_mutability, new_mutability = _mutability(old_entry), _mutability(new_entry)
            if old_mutability != new_mutability:
                changes.append(
                    Change(
                        kind="constructor-mutability-changed",
                        breaking=True,
                        entry_type=entry_type,
                        signature=entry_type,
                        detail=f"{old_mutability} -> {new_mutability}",
                    )
                )
    return changes


def diff_abis(old_abi: List[Dict[str, Any]], new_abi: List[Dict[str, Any]]) -> Diff:
    """Compare two parsed ABIs and return every difference, breaking ones first."""
    old_functions = _group(old_abi, ENTRY_FUNCTION)
    new_functions = _group(new_abi, ENTRY_FUNCTION)
    old_events = _group(old_abi, ENTRY_EVENT)
    new_events = _group(new_abi, ENTRY_EVENT)

    changes: List[Change] = []
    changes.extend(_diff_functions(old_functions, new_functions))
    changes.extend(_diff_events(old_events, new_events))
    for entry_type in (ENTRY_CONSTRUCTOR, ENTRY_FALLBACK, ENTRY_RECEIVE):
        changes.extend(_diff_single(old_abi, new_abi, entry_type))

    changes.sort(key=lambda change: (not change.breaking, change.entry_type, change.signature, change.kind))
    return Diff(changes=changes)
