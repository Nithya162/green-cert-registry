"""
Shared Web3.py helpers for the oracle (oracle.py) and the producer tool (producer.py).

Connection settings come from .env (see .env.example):
    RPC_URL            blockchain endpoint (default http://127.0.0.1:8545)
    DEPLOYMENT_FILE    addresses + ABIs written by scripts/deploy.js
                       (default deployments/localhost.json)

Private keys are read from .env too. On a local Hardhat chain only, the
well-known public Hardhat test keys are used as a fallback so the demo runs
with zero setup. These keys are published by Hardhat and hold no real value;
they are never used on any other chain.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv
from web3 import Web3
from web3.exceptions import ContractCustomError, ContractLogicError

REPO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(REPO_ROOT / ".env")

HARDHAT_CHAIN_ID = 31337

# Public Hardhat accounts #1 (Data Checker) and #2 (Sunny Farm), see deploy.js
HARDHAT_TEST_KEYS = {
    "CHECKER_PRIVATE_KEY": "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d",
    "PRODUCER_PRIVATE_KEY": "0x5de4111afa1a4b94908f83103eb1f1706367c2e68ca870fc3fb9a804cdab365a",
}

READING_STATUS = ["Pending", "Approved", "Flagged", "Rejected"]


class ChainError(RuntimeError):
    """A transaction or call was rejected; message names the contract error."""


class Chain:
    """Connection to the deployed RoleRegistry and CertificateRegistry."""

    def __init__(self, rpc_url: Optional[str] = None, deployment_file: Optional[str] = None):
        self.w3 = Web3(Web3.HTTPProvider(rpc_url or os.getenv("RPC_URL", "http://127.0.0.1:8545")))
        if not self.w3.is_connected():
            raise ChainError("Cannot reach the blockchain. Is `npx hardhat node` running?")

        path = Path(deployment_file or os.getenv("DEPLOYMENT_FILE", REPO_ROOT / "deployments" / "localhost.json"))
        if not path.exists():
            raise ChainError(f"{path} not found. Run `npm run deploy:local` first.")
        self.deployment = json.loads(path.read_text())

        self.chain_id = self.w3.eth.chain_id
        if self.chain_id != self.deployment["chainId"]:
            raise ChainError(f"Connected to chain {self.chain_id} but {path.name} is for chain "
                             f"{self.deployment['chainId']}")

        c = self.deployment["contracts"]
        self.roles = self.w3.eth.contract(address=c["RoleRegistry"]["address"], abi=c["RoleRegistry"]["abi"])
        self.certs = self.w3.eth.contract(address=c["CertificateRegistry"]["address"],
                                          abi=c["CertificateRegistry"]["abi"])

    # ------------------------------------------------------------------
    def account(self, env_name: str):
        """Loads the signing account whose private key is in env var `env_name`."""
        key = os.getenv(env_name)
        if not key and self.chain_id == HARDHAT_CHAIN_ID:
            key = HARDHAT_TEST_KEYS.get(env_name)
        if not key:
            raise ChainError(f"Set {env_name} in .env")
        return self.w3.eth.account.from_key(key)

    def send(self, account, fn) -> Any:
        """
        Signs and sends a contract call, waits for it to be mined, and returns
        the receipt. Contract errors are decoded into their Solidity names.
        """
        try:
            tx = fn.build_transaction({
                "from": account.address,
                "nonce": self.w3.eth.get_transaction_count(account.address),
                "chainId": self.chain_id,
            })
        except (ContractCustomError, ContractLogicError) as err:
            # build_transaction estimates gas first, so a revert shows up here
            raise ChainError(self.decode_error(err)) from err
        signed = account.sign_transaction(tx)
        tx_hash = self.w3.eth.send_raw_transaction(signed.raw_transaction)
        receipt = self.w3.eth.wait_for_transaction_receipt(tx_hash)
        if receipt.status != 1:
            raise ChainError(f"Transaction {tx_hash.hex()} reverted")
        return receipt

    def decode_error(self, err: Exception) -> str:
        """Turns raw revert data into e.g. 'DuplicateDataHash(0x...)'."""
        data = getattr(err, "data", None)
        if isinstance(data, dict):  # some nodes wrap it as {"message": ..., "data": "0x..."}
            data = data.get("data")
        if isinstance(data, str) and data.startswith("0x") and len(data) >= 10:
            selector = data[:10]
            for contract in (self.certs, self.roles):
                for item in contract.abi:
                    if item.get("type") != "error":
                        continue
                    types = [i["type"] for i in item["inputs"]]
                    signature = f"{item['name']}({','.join(types)})"
                    if "0x" + Web3.keccak(text=signature).hex().removeprefix("0x")[:8] == selector:
                        args = self.w3.codec.decode(types, bytes.fromhex(data[10:])) if types else ()
                        shown = ", ".join("0x" + a.hex() if isinstance(a, bytes) else str(a) for a in args)
                        return f"{item['name']}({shown})"
        return str(err)

    # ------------------------------------------------------------------
    def reading(self, reading_id: int) -> dict:
        """Reads one reading from the chain as a plain dict."""
        r = self.certs.functions.getReading(reading_id).call()
        return {
            "id": r[0], "producer": r[1], "periodStart": r[2], "periodEnd": r[3],
            "energyKWh": r[4], "dataHash": "0x" + r[5].hex().removeprefix("0x"),
            "status": READING_STATUS[r[6]], "flagReason": r[7],
        }

    def capacity_kw(self, producer: str) -> int:
        return self.roles.functions.getProducer(producer).call()[3]
