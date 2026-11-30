# Tests

| Suite | File | What it covers |
|---|---|---|
| RoleRegistry | `RoleRegistry.test.js` | registration, removal, suspension, Data Checker, separation of duties, AccessControl overrides, every revert |
| CertificateRegistry | `CertificateRegistry.test.js` | reading validation (period, overlap, energy, capacity, hash), issuing and carry-forward, flag and review, transfer, retire, lookups, emergency pause, gas bound |
| End-to-end | `Lifecycle.test.js` | every stakeholder in one story, incl. fraud handling and event-based audit trail |
| Data Checker | `../data-checker/tests/test_checker.py` | the four rules and their boundaries, history, fingerprint (matches ethers/Solidity), full approve-or-flag decision, fake injection, evaluation |

Shared setup is in `helpers.js` (`deployFixture` + `loadFixture` snapshots).

```bash
npm test               # 82 contract tests
npm run coverage       # line/branch coverage report (coverage/index.html)
npm run test:gas       # gas cost of every function
npm run test:python    # 38 Data Checker tests
```
