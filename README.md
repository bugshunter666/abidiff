# abidiff

[![ci](https://github.com/bugshunter666/abidiff/actions/workflows/ci.yml/badge.svg)](https://github.com/bugshunter666/abidiff/actions/workflows/ci.yml)

`pipx install git+https://github.com/bugshunter666/abidiff`

There is no PyPI package. Install it from the repository, as above.

`abidiff` compares two contract ABIs and tells you which of the differences break something that was written against the old one.

An ABI is the contract's public surface: functions, their inputs and outputs, mutability, events and the constructor. When a contract is upgraded behind a proxy, the ABI can change while the address stays the same, and clients, keeper bots, indexers and front ends written against the old ABI are the ones that break. `abidiff` reads both ABI files and classifies every difference as breaking or non-breaking.

## Usage

```
abidiff old.json new.json
```

`old.json` and `new.json` are ABI lists. A build artifact that carries its ABI under an `abi` key is also accepted, so Hardhat and Foundry artifacts work without extracting anything first.

## Example

Both files below are in [`examples/`](examples/): `vault-old.json` and `vault-new.json` describe two versions of the same vault.

```
$ abidiff examples/vault-old.json examples/vault-new.json
old: examples/vault-old.json
new: examples/vault-new.json

breaking changes: 4
  constructor-inputs-changed: constructor  ((address) -> (address,address))
  event-indexing-changed: Withdrawn(address,uint256)  (the topic hash changes, so existing filters miss it)
  mutability-changed: deposit(uint256)  (payable -> nonpayable)
  function-removed: owner()  (callers of this function will revert or fail to encode the call)

non-breaking changes: 4
  event-added: Paused(address)  (new topic)
  input-names-changed: balanceOf(address)  (names only, the selector is unchanged)
  function-added: totalAssets()  (new callable surface)
  receive-added: receive  (the contract now declares a receive)
```

That output is what the tool printed on 20 December 2026, version 0.1.0, from the two files in this repository, with no edits.

Add `--json` for a machine-readable result:

```
$ abidiff examples/vault-old.json examples/vault-new.json --json
{
  "breakingCount": 4,
  "nonBreakingCount": 4,
  "breaking": [
    {
      "kind": "constructor-inputs-changed",
      "breaking": true,
      "entryType": "constructor",
      "signature": "constructor",
      "detail": "(address) -> (address,address)"
    },
    ...
  ],
  "nonBreaking": [ ... ]
}
```

## Exit codes

| code | meaning |
| --- | --- |
| 0 | no differences, or `--fail-on-breaking` was given and every difference is non-breaking |
| 1 | differences were found, or with `--fail-on-breaking`, a breaking difference was found |
| 2 | the tool could not run: a file is missing, the JSON is invalid, or the ABI is not one it can read |

`--fail-on-breaking` narrows the failure to breaking changes only. Without it, any difference fails, which is the stricter setting and the one to use when you want a human to look at every change.

## What counts as breaking

Breaking:

- a function that existed is gone
- a function's input types changed, which shows up as one signature removed and another added
- a function's output types changed
- `payable` was removed from a function
- a function changed between mutating and read-only, in either direction, other than `view` and `pure` between themselves
- an event was removed
- an event's `indexed` flags changed, which changes the topic hash
- the constructor's inputs changed
- `fallback` or `receive` was removed

Not breaking:

- a function was added
- an event was added
- `payable` was added to a function
- `view` and `pure` swapped
- input names changed, since names are not part of the selector
- `fallback` or `receive` was added

## Limits

- It reads the ABI only. It does no semantic analysis of the source and no execution of the bytecode.
- An ABI shows the interface, not what the function does. A function that keeps its signature can still change behaviour in a way this tool will not see.
- Storage layout is not in the ABI. Slot and packing changes, and the storage gaps in upgradeable contracts, are invisible here; use a storage layout diff for those.
- A change to the bytecode with an unchanged ABI is not reported, because nothing in the ABI changed.
- Duplicate signatures inside one ABI are rejected rather than guessed at.

## Development

```
git clone https://github.com/bugshunter666/abidiff
cd abidiff
python3 -m unittest discover -s tests
```

The tests use only the standard library and run on Python 3.10 and 3.12. There are no runtime dependencies.

## License

MIT. See [LICENSE](LICENSE).
