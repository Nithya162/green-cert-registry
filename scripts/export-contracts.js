// Copies the compiled contracts (ABI + bytecode) to app/contracts.json so the
// Streamlit demo can deploy them on its built-in blockchain without Hardhat.
// Run after changing a contract:  npm run export:contracts
const fs = require("fs");
const path = require("path");
const hre = require("hardhat");

async function main() {
  await hre.run("compile");
  const out = {};
  for (const name of ["RoleRegistry", "CertificateRegistry"]) {
    const { abi, bytecode } = await hre.artifacts.readArtifact(name);
    out[name] = { abi, bytecode };
  }
  const file = path.join(__dirname, "..", "app", "contracts.json");
  fs.writeFileSync(file, JSON.stringify(out));
  console.log(`Saved ${path.relative(process.cwd(), file)}`);
}

main().catch((e) => { console.error(e); process.exitCode = 1; });
