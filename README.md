# abidiff

`pipx install git+https://github.com/bugshunter666/abidiff`

```
pipx install abidiff
```

## Example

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

MIT. Source and issues: https://github.com/bugshunter666/abidiff
