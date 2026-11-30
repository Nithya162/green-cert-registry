// Hardhat configuration: compiler version, networks and reporting tools.
// Private values (RPC URL, private keys) are read from .env, never written here.
require("@nomicfoundation/hardhat-toolbox");
require("dotenv").config();

const { SEPOLIA_RPC_URL, DEPLOYER_PRIVATE_KEY, CHECKER_PRIVATE_KEY } = process.env;

module.exports = {
  solidity: {
    version: "0.8.24",
    // The optimizer lowers gas cost of every call (runs = expected calls per function)
    settings: { optimizer: { enabled: true, runs: 200 } },
  },
  networks: {
    // Local blockchain started with `npx hardhat node`
    localhost: {
      url: "http://127.0.0.1:8545",
    },
    // Public test network (free test ETH from a faucet).
    // Two keys: the deployer becomes the regulator, the checker key is the oracle.
    sepolia: {
      url: SEPOLIA_RPC_URL || "",
      accounts: [DEPLOYER_PRIVATE_KEY, CHECKER_PRIVATE_KEY].filter(Boolean),
    },
  },
  // `npm run test:gas` prints the gas cost of every contract function
  gasReporter: {
    enabled: process.env.REPORT_GAS === "true",
    currency: "USD",
  },
};
