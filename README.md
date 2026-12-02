# Green Certificate Registry

**Renewable energy certificates on a blockchain: one owner, one permanent history, checked data.**

CSE 540: Engineering Blockchain Applications · Project 3 (Open Innovation) · Team G3
Shri Nithya, Akash Radhakrishnan Jayasankar, Nithyashree Ravikumar, Mithun Menon, Lakshmi Chandana Koyya

### ▶ [Open the live demo](https://green-cert-registry-6whqkevgfvz2hm68dygzmx.streamlit.app/)

[![Open in Streamlit](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://green-cert-registry-6whqkevgfvz2hm68dygzmx.streamlit.app)

Click the link and the app starts in your browser: no installation, wallet, keys or sign-up. Each visitor gets
a fresh private blockchain running the project's real smart contracts, with demo farms and companies already
registered, so you can click anything without breaking it for others. (The first load can take up to a minute
while the app wakes up.)

---

## What is this, in one minute?

When a solar farm produces **1 MWh** of clean electricity it can receive one **Renewable Energy Certificate**.
Companies buy and "retire" (use) these certificates to prove they used clean energy. Two things go wrong today:

- **The same certificate is counted twice**, because registries are separate.
- **Fake meter data** creates certificates for energy that was never produced.

This project fixes both:

| Step | What happens | Why it can be trusted |
|---|---|---|
| 1. A farm reports its energy | Hourly meter data is submitted; its **fingerprint** (hash) is stored on the blockchain | Editing the data later would change the fingerprint |
| 2. A checker verifies it | An independent **Data Checker** compares the data with sunlight and the farm's capacity | Impossible values (power at night, more than the panels can make) are flagged |
| 3. Certificates are issued | One certificate per 1,000 kWh, owned by the farm | Only verified data creates certificates |
| 4. Certificates are sold and used | Sold only to registered companies, then retired **once** | A retired certificate is locked forever: no double counting |

## How to use the demo

| Tab | What to do | Time |
|---|---|---|
| **Guided demo** | Click six buttons in order and read what happens: report → verify → sell → retire → cheating stopped → regulator decides | 2 min |
| **Process your own data** | Register your own farm, type or upload 24 hours of energy and sunlight (today's date is filled in), and watch every stage: fingerprint → smart contract checks → hour-by-hour Data Checker → certificates | 3 min |
| **Try it yourself** | Pick a role (farm, company, Data Checker, regulator, or an outsider) and follow the **Things to try** list. As a farm, submit a reading (today's date is filled in), then click **Run the Data Checker now** to see it approved or flagged | free |
| **Registry** | The public record: every certificate with its full history, every reading, every member | |

Blocked actions are explained in plain English, with the smart contract's error underneath. The sidebar shows the
technical details: chain ID, block number, contract addresses, accounts and the last transaction's gas.

> **Note on dates:** the blockchain refuses readings for time that has not happened yet, so a reading for *today*
> covers the hours finished so far (UTC). Each farm reports each period once, in time order.

**Status: final deliverable.** Two smart contracts, an off-chain Data Checker oracle (Web3.py), a producer tool,
a web interface with MetaMask, the Streamlit demo, 82 contract tests with 100% coverage, 38 Data Checker tests,
and a detection-rate evaluation.

---

## Contents

1. [Project description](#1-project-description)
2. [Repository structure](#2-repository-structure)
3. [Smart contracts](#3-smart-contracts)
4. [Data Checker (off-chain oracle)](#4-data-checker-off-chain-oracle)
5. [Dependencies](#5-dependencies)
6. [Setup](#6-setup)
7. [Running the system](#7-running-the-system) (Streamlit app, terminal demo, full local system)
8. [Deploying to Sepolia](#8-deploying-to-sepolia)
9. [Testing and evaluation](#9-testing-and-evaluation)
10. [Design decisions and limitations](#10-design-decisions-and-limitations)
11. [Team](#11-team)

---

## 1. Project Description

When a solar or wind farm generates clean electricity, it receives **Renewable Energy Certificates (RECs)**, where one certificate represents 1 MWh. Companies buy these certificates to prove they use clean energy.

Today, two problems weaken trust in these certificates:

1. **Double counting:** certificates are tracked in separate registries, so the same certificate can be sold or claimed twice.
2. **False claims:** few checks confirm the meter data, so a producer can over report generation and receive certificates with no real clean energy behind them.

Our system solves both:

- A **blockchain registry** gives every certificate a unique ID and a permanent history (issued, transferred, retired). A retired certificate can never be transferred or claimed again.
- An **off-chain Data Checker** validates generation data **before** certificates are created and flags readings that do not make sense, such as solar power at night or output higher than the panels can produce.
- **On-chain checks** reject readings that are impossible even without outside data, such as a 500 kW farm claiming 20 MWh in one day.

### Stakeholders and Access Control

| Role | Who | Allowed actions | Where |
|---|---|---|---|
| **Regulator** | Energy authority | Register producers and buyers, remove buyers, suspend and reinstate producers, set the Data Checker, review flagged readings, pause the system | Web interface (Regulator tab) |
| **Producer** | Registered solar or wind farm | Submit generation readings for its own farm, sell its certificates | `producer.py`, web interface (Producer tab) |
| **Data Checker** | Off-chain validation service (oracle) | Approve readings (issues certificates) or flag them | `oracle.py` (automatic), web interface (manual) |
| **Buyer** | Registered company | Receive, resell, and retire certificates it owns | Web interface (My certificates tab) |
| **Public** | Anyone | View any reading, producer, certificate and its full history | Web interface (Public lookup tab) |

**How members join:** a farm or company applies off chain, the regulator verifies its documents (licence, meter ID), and only then registers its wallet address on chain. No account can give itself a role.

**Separation of duties (enforced on chain):** an address can hold only one of Producer, Buyer or Data Checker, and a regulator can hold none of them. So a farm can never approve or review its own readings.

### Architecture

```
            OFF CHAIN                                         ON CHAIN
 ┌──────────────────────┐  submitReading(hash)      ┌──────────────────┐   role checks   ┌───────────────────────┐
 │ Producer tool        │──────────────────────────▶│                  │◀────────────────│ RoleRegistry          │
 │ producer.py          │                           │ Certificate-     │                 │ (who can do what,     │
 │  meter data ──▶ JSON │──┐                        │ Registry         │                 │  OpenZeppelin         │
 └──────────────────────┘  │ data/submissions/      │ (readings,       │                 │  AccessControl)       │
                           │  <dataHash>.json       │  certificates,   │                 └───────────▲───────────┘
 ┌──────────────────────┐  │                        │  events)         │                             │
 │ Data Checker oracle  │◀─┘ approveReading /       │                  │                             │
 │ oracle.py + rules    │──────────────────────────▶│                  │                             │
 └──────────────────────┘    flagReading            └────────▲─────────┘                             │
                                                             │ ethers.js                             │
 ┌──────────────────────┐                           ┌────────┴─────────────────────────────────────────┴──┐
 │ Regulator, Producer, │──────────────────────────▶│ Web interface (frontend/, MetaMask or local accounts)│
 │ Buyer, Public        │                           └─────────────────────────────────────────────────────┘
 └──────────────────────┘
```

### Certificate Lifecycle

```
Producer submits reading ──▶ on-chain checks (period, capacity, unique hash)
                                 │
                         Data Checker validates raw data
                                 │
                 ┌───────────────┴────────────────┐
              valid                          suspicious
                 │                                │
        approveReading()                   flagReading(reason)
                 │                                │
       Certificates issued            Regulator reviewFlaggedReading()
   (1 per 1000 kWh, rest carried)        approve ──▶ certificates issued
                 │                       reject  ──▶ Rejected forever
    transferCertificate() to a Buyer
                 │
    retireCertificate(note) ──▶ locked forever (no double counting)
```

---

## 2. Repository Structure

```
green-cert-registry/
├── contracts/
│   ├── interfaces/
│   │   ├── IRoleRegistry.sol          # Role types, custom errors, events, function docs
│   │   └── ICertificateRegistry.sol   # Reading/certificate types, errors, events, function docs
│   ├── RoleRegistry.sol               # Membership + access control (OpenZeppelin AccessControl)
│   └── CertificateRegistry.sol        # Readings and certificates (OpenZeppelin Pausable)
├── test/
│   ├── helpers.js                     # Shared fixture (deploys + registers every role)
│   ├── RoleRegistry.test.js
│   ├── CertificateRegistry.test.js
│   └── Lifecycle.test.js              # End-to-end scenario
├── scripts/
│   ├── deploy.js                      # Deploys, sets checker, seeds demo members, saves ABIs
│   └── demo.js                        # Scripted story incl. 7 blocked cheating attempts
├── data-checker/
│   ├── checker.py                     # Rules, fingerprint, approve/flag decision, data loaders
│   ├── chain.py                       # Web3.py connection + error decoding
│   ├── oracle.py                      # Data Checker oracle (reads pending readings, decides on chain)
│   ├── producer.py                    # Producer tool (builds submission, submits reading)
│   ├── evaluate.py                    # Detection-rate evaluation
│   ├── results/evaluation.md          # Latest evaluation output
│   ├── tests/test_checker.py          # pytest suite
│   └── requirements.txt
├── streamlit_app.py                   # Interactive demo app (Streamlit)
├── app/
│   ├── demo_chain.py                  # Private in-memory chain, demo members, plain-English errors
│   └── contracts.json                 # Compiled contracts (npm run export:contracts)
├── .streamlit/config.toml             # Light theme in ASU colours
├── frontend/
│   ├── index.html, app.js, style.css  # Web interface for all stakeholders
│   └── vendor/ethers.umd.min.js       # ethers v6 (bundled, works offline)
├── data/
│   ├── sample/                        # Synthetic 14-day sample + generator
│   └── README.md                      # Dataset instructions (Kaggle)
├── deployments/                       # Written by deploy.js (addresses + ABIs)
├── hardhat.config.js
├── package.json
├── .env.example                       # Template for private settings
└── README.md
```

---

## 3. Smart Contracts

All contracts use Solidity 0.8.24 (built-in overflow checks), **custom errors** for every failure (cheaper than revert strings and testable by name), and NatSpec comments. Interfaces hold the types, errors, events and function documentation; implementations hold the logic.

### `RoleRegistry.sol`

| Function | Who can call | Purpose |
|---|---|---|
| `registerProducer(address, name, meterId, location, capacityKW)` | Regulator | Add a verified farm |
| `registerBuyer(address, name)` | Regulator | Add a verified company |
| `removeBuyer(address, reason)` | Regulator | Stop a company receiving certificates (it keeps the ones it owns) |
| `suspendProducer(address, reason)` | Regulator | Block a producer caught cheating |
| `reinstateProducer(address)` | Regulator | Re-enable a suspended producer |
| `setDataChecker(address)` | Regulator | Set the single oracle account (old one loses the role) |
| `grantRole / revokeRole(REGULATOR_ROLE, …)` | Admin | Add or remove more regulators |
| `isRegulator`, `isActiveProducer`, `isBuyer`, `isDataChecker`, `getProducer`, `getBuyerName` | Anyone | Role lookups |

Validation: zero addresses, empty name/meter/location/reason, zero capacity, duplicate registration, and role conflicts are all rejected. The generic `grantRole`/`revokeRole`/`renounceRole` are blocked for Producer, Buyer and Checker roles (`UseDedicatedFunction`), so nobody can skip the stored details or the one-checker rule.

### `CertificateRegistry.sol`

**1 certificate = 1 MWh**; energy below 1 MWh carries forward to the producer's next reading.

| Function | Who can call | Purpose |
|---|---|---|
| `submitReading(periodStart, periodEnd, energyKWh, dataHash)` | Active producer | Submit generation data and its fingerprint |
| `approveReading(readingId)` | Data Checker | Approve and issue certificates |
| `flagReading(readingId, reason)` | Data Checker | Flag a suspicious reading |
| `reviewFlaggedReading(readingId, approve)` | Regulator | Final decision on a flagged reading |
| `pause()` / `unpause()` | Regulator | Emergency stop for all state changes |
| `transferCertificate(certificateId, to)` | Certificate owner | Sell to a registered buyer |
| `retireCertificate(certificateId, note)` | Certificate owner | Use the certificate (permanent) |
| `getReading`, `getCertificate`, `getCertificatesOf`, `getPendingEnergyKWh`, `totalReadings`, `totalCertificates`, `isDataHashUsed` | Anyone | Public verification |

On-chain validation in `submitReading`:

| Check | Error |
|---|---|
| Period ends after it starts and is not in the future | `InvalidPeriod` |
| Period at most 31 days | `PeriodTooLong` |
| Energy > 0 and at most 100 MWh per reading | `ZeroEnergy`, `EnergyAboveLimit` |
| Energy ≤ capacity × hours × 105% | `ExceedsCapacity` |
| Data hash present and never used before (by anyone) | `InvalidDataHash`, `DuplicateDataHash` |
| Period starts after the farm's previous reading (no hour claimed twice) | `OverlappingPeriod` |

Other rules: only Pending readings can be approved or flagged and only Flagged ones reviewed (`InvalidReadingStatus`); readings of a suspended producer are never approved (`ProducerNotActive`); transfers only to registered buyers and never to yourself (`ReceiverNotBuyer`, `SelfTransfer`); retired certificates are locked (`CertificateAlreadyRetired`); unknown IDs revert (`ReadingNotFound`, `CertificateNotFound`).

### Events (public audit trail)

`ProducerRegistered`, `BuyerRegistered`, `BuyerRemoved`, `ProducerSuspended`, `ProducerReinstated`, `DataCheckerUpdated`, `ReadingSubmitted`, `ReadingApproved`, `ReadingFlagged`, `FlaggedReadingReviewed`, `CertificateIssued`, `CertificateTransferred`, `CertificateRetired`, `Paused`, `Unpaused`. The web interface rebuilds each certificate's history from these events.

---

## 4. Data Checker (off-chain oracle)

A blockchain keeps records safe from later edits but cannot tell whether data was true when entered. The Data Checker fills that gap.

**Submission and fingerprint.** For each reading the producer saves the raw hourly data as `data/submissions/<dataHash>.json`. The `dataHash` stored on chain is `keccak256("<producer>|<periodStart>|<periodEnd>|<hour>,<Wh>,<W/m²>;…")`. Values are integers, so Python (`checker.py`), JavaScript (`app.js`) and Solidity produce the identical hash (verified by a unit test). Producer and period are part of the hash, so the same data cannot be reused for another farm or time window.

**Decision (`checker.decide`)** for every Pending reading:

1. Raw data file exists and its hash matches the on-chain `dataHash` (not edited after submitting).
2. Producer and period in the file match the on-chain reading.
3. Claimed energy equals the metered total (no over-claiming).
4. Every hour passes the four plausibility rules:

| Rule | Flags |
|---|---|
| Night generation | Power reported with no sunlight |
| Output vs. sunlight | Output more than 120% of what the measured sunlight explains |
| Capacity limit | Output above 105% of installed capacity in one hour |
| Sudden spike | Output more than 3× the farm's usual level at that hour (learned from approved data) |

Valid → `approveReading`; otherwise → `flagReading` with a short reason for the regulator.

---

## 5. Dependencies

| Tool | Version | Used for |
|---|---|---|
| [Node.js](https://nodejs.org) | 18 or newer | Hardhat, tests, deploy |
| [Hardhat](https://hardhat.org) + toolbox | 2.x | Compile, test, coverage, gas report, local chain |
| [OpenZeppelin Contracts](https://docs.openzeppelin.com/contracts/5.x/) | 5.x | `AccessControl`, `Pausable` |
| Solidity | 0.8.24 (optimizer on, 200 runs) | Smart contract language |
| [ethers.js](https://docs.ethers.org/v6/) | 6.x (bundled in `frontend/vendor`) | Web interface |
| [Python](https://www.python.org) | 3.10 or newer | Data Checker |
| web3.py, pandas, python-dotenv, pytest | see `data-checker/requirements.txt` | Oracle, data loading, tests |
| [MetaMask](https://metamask.io) | optional | Wallet for Sepolia (not needed locally) |

---

## 6. Setup

```bash
# 1. Clone and install contract dependencies
git clone <this repository's URL>   # the green "Code" button on the GitHub page
cd green-cert-registry
npm install

# 2. Compile the contracts
npx hardhat compile

# 3. Data Checker environment (the npm scripts expect it at data-checker/venv)
#    Run this once. If it already exists, delete it first (rm -rf data-checker/venv):
#    creating it twice, or with conda's "(base)" active, mixes two Pythons and breaks it.
conda deactivate 2>/dev/null   # only if you use Anaconda
python3 -m venv data-checker/venv
data-checker/venv/bin/pip install -r data-checker/requirements.txt
# Windows: data-checker\venv\Scripts\pip install -r data-checker\requirements.txt

# 4. Private settings (only needed for Sepolia)
cp .env.example .env
```

---

## 7. Running the System

### Interactive demo app (Streamlit, easiest way to try everything)

`streamlit_app.py` runs the real compiled contracts on a private in-memory blockchain for each visitor
(eth-tester + py-evm), with demo members already registered and the real Data Checker rules. Nobody
needs MetaMask, keys or test ETH, and one visitor cannot affect another.

| Page | What you can do |
|---|---|
| **Guided demo** | Six one-click steps: farm reports energy → Data Checker approves → farm sells → company retires → cheating attempts are stopped → regulator rejects the fake reading |
| **Process your own data** | Register your own farm (name, location, capacity), pick a day, type or upload 24 hourly values of energy and sunlight, optionally claim a custom amount. The page shows each stage: keccak256 fingerprint → on-chain checks (pass/fail per check, transaction hash and gas) → Data Checker result for every hour and rule → certificates issued or reading flagged |
| **Try it yourself** | Act as any stakeholder (regulator, two farms, Data Checker, two companies, an unregistered farm) and do anything that role may do, including submitting fake data |
| **Registry** | Public record: every certificate with its history, every reading, every member |
| **How it works** | The problem, the roles, and what is checked on chain and off chain |

Every blocked action is explained in plain English, with the smart contract's error underneath.

**Run locally**
```bash
data-checker/venv/bin/pip install -r requirements.txt
npm run app
```

**Host it for free on Streamlit Community Cloud**
1. Push the repository to GitHub (it must include `app/contracts.json`, `.streamlit/config.toml` and `requirements.txt`).
2. Go to <https://share.streamlit.io>, sign in with GitHub, click **Create app**.
3. Choose this repository (`green-cert-registry`), branch `main`, main file `streamlit_app.py`.
4. After it deploys, copy the app's address into the "Open the live demo" link at the top of this README.
5. Under **Advanced settings** choose Python **3.12**, then **Deploy**.

After changing a contract, run `npm run export:contracts` so the app uses the new bytecode.

### Quick terminal demo (no setup beyond `npm install`)

```bash
npm run demo
```

Runs the whole story on an in-memory chain: registration, an approved reading, certificate transfer and retirement, **7 blocked cheating attempts** (double sale, double retirement, data reuse, unregistered farm, self-approval, sale to an unregistered account, impossible energy claim), and a flagged reading rejected by the regulator followed by suspension.

### Full system on a local blockchain

Use three terminals from the project folder.

**Terminal 1: start a local blockchain**
```bash
npm run node
```

**Terminal 2: deploy, then act as producer and Data Checker**
```bash
npm run deploy:local
```
This deploys both contracts, sets the Data Checker, registers *Sunny Farm*, *Windy Farm*, *Company X* and *Company Y* (Hardhat test accounts #2 to #5), and writes `deployments/localhost.json` and `frontend/deployment.json`.

```bash
# Sunny Farm submits three honest days and one fake day
data-checker/venv/bin/python data-checker/producer.py --day 2026-01-01
data-checker/venv/bin/python data-checker/producer.py --day 2026-01-02
data-checker/venv/bin/python data-checker/producer.py --day 2026-01-03
data-checker/venv/bin/python data-checker/producer.py --day 2026-01-04 --fake night   # or double, spike, overclaim

# The Data Checker reviews everything pending
npm run oracle
```
Expected output: the honest days are `[APPROVE]`d and certificates issued; the fake day is `[FLAG]`ged with the reason. Use `npm run oracle -- --watch` to keep the oracle running.

**Terminal 3: web interface**
```bash
npm run frontend
```
Open <http://localhost:8080>. On the local chain, pick an account from the drop-down (no wallet needed):

| Account | Try this |
|---|---|
| **Sunny Farm** | *My certificates*: transfer a certificate to Company X (`0x90F79bf6EB2c4f870365E785982E1f101E93b906`). *Producer*: see your readings and carried-forward energy. |
| **Company X** | *My certificates*: retire the certificate with a claim note, or resell to Company Y. |
| **Regulator** | *Regulator*: approve or reject flagged readings, register or remove members, suspend a farm, pause the system. |
| **Data Checker** | *Data Checker*: approve or flag pending readings by hand. |
| Read-only | *Public lookup*: certificate history timeline, producer details, all readings. |

Failed actions show the contract's error name (e.g. `ReceiverNotBuyer(0x…)`).

> Restarting `npm run node` wipes the chain: run `npm run deploy:local` again afterwards.

---

## 8. Deploying to Sepolia

1. Create two **test** wallets (regulator and Data Checker), fund them with Sepolia ETH from a faucet.
2. Fill `SEPOLIA_RPC_URL`, `DEPLOYER_PRIVATE_KEY` and `CHECKER_PRIVATE_KEY` in `.env`.
3. Deploy (no demo members are registered on public networks):
   ```bash
   npm run deploy:sepolia
   ```
4. Run the oracle against Sepolia:
   ```bash
   RPC_URL=$SEPOLIA_RPC_URL DEPLOYMENT_FILE=deployments/sepolia.json npm run oracle
   ```
5. Serve the frontend (`npm run frontend`), connect MetaMask on Sepolia as the regulator and register members from the *Regulator* tab.

---

## 9. Testing and Evaluation

```bash
npm test               # 82 contract tests
npm run coverage       # coverage report
npm run test:gas       # gas per function
npm run test:python    # 38 Data Checker tests
data-checker/venv/bin/python data-checker/evaluate.py   # detection rate
```

### Contract tests: 82 passing, 100% coverage

| File | % Statements | % Branches | % Functions | % Lines |
|---|---|---|---|---|
| CertificateRegistry.sol | 100 | 100 | 100 | 100 |
| RoleRegistry.sol | 100 | 100 | 100 | 100 |

The tests check every function for its happy path, events, every custom error, access by every wrong role, and edge cases: exact capacity and period boundaries, carry-forward across readings and producers, readings left in the queue when a farm is suspended, removed buyers, replaced checkers, pause/unpause, and the worst-case gas of the issuing loop. See [`test/README.md`](test/README.md).

### Gas costs (optimizer on)

| Function | Average gas |
|---|---|
| `registerProducer` | 197,319 |
| `registerBuyer` | 82,248 |
| `submitReading` | 232,380 |
| `approveReading` (0 certificates → 100 certificates) | 87,925 → 14,210,731 (~142k per certificate) |
| `flagReading` | 84,277 |
| `transferCertificate` | 92,592 |
| `retireCertificate` | 76,208 |
| Deployment: RoleRegistry / CertificateRegistry | 1,586,357 / 1,925,071 |

### Data Checker detection rate

From [`data-checker/results/evaluation.md`](data-checker/results/evaluation.md) (bundled sample, 10% fakes, 50 random runs):

| Fake type | Detection rate |
|---|---|
| Night generation | 100% |
| Doubled output | 100% |
| Sudden spike | 100% |
| Subtle +20% over-reporting | 0.5% |

Precision 100%, false positive rate on genuine readings 0%. Obvious fraud is caught reliably. Small over-reporting that stays within normal panel efficiency is not, which is the expected limit of rule-based checks (see below). The sample data is synthetic; run `evaluate.py --kaggle …` for the real dataset ([`data/README.md`](data/README.md)).

---

## 10. Design Decisions and Limitations

- **Two contracts.** Roles live in `RoleRegistry`, certificates in `CertificateRegistry`. Each can be reasoned about and tested alone, and a new certificate contract could reuse the same members.
- **Certificates as records, not ERC-721 tokens.** RECs may only move between registered buyers and must never move after retirement. A custom registry enforces that directly; a standard token would allow transfers to any address.
- **Gas bound.** Issuing loops over certificates, so one reading is capped at 100 MWh (≈14M gas, under the 30M block limit). Large farms submit shorter periods. A test verifies the worst case.
- **Two validation layers.** Cheap, objective checks on chain; data-heavy checks off chain. The chain stores only the 32-byte fingerprint, not the raw data.
- **Trust in the oracle.** The Data Checker is a single trusted account, which the regulator can replace and every decision is public. Future work: several independent checkers voting, and 2-of-3 regulator approval for membership changes.
- **Rule-based detection** misses small, consistent over-reporting (+20%). Future work: compare neighbouring farms' output and use anomaly detection trained on history.
- **Off-chain data availability.** Raw submission files are shared through a folder here. In production they would go to IPFS or a shared storage service, with only the hash on chain (as now).

---

## 11. Team

| Member | Role |
|---|---|
| Akash | Smart Contract Developer |
| Chandana | Testing and Documentation |
| Mithun | Frontend Developer (Ethers.js, MetaMask) |
| Nithya | Integration Developer (Web3.py connector) |
| Shri Nithya | Data Checker (Python, plausibility rules, hashing) |
