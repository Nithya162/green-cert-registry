// Deploys the system and saves everything the other tools need.
//
//   1. RoleRegistry, with the deployer as the first regulator
//   2. CertificateRegistry, linked to RoleRegistry
//   3. Sets the Data Checker (oracle) account
//   4. On a local chain: registers demo members (farms and companies)
//   5. Writes deployments/<network>.json (addresses + ABIs) for the
//      Python oracle/producer and frontend/deployment.json for the web app
//
// Usage:
//   npx hardhat node                                       # terminal 1
//   npx hardhat run scripts/deploy.js --network localhost  # terminal 2
//   npx hardhat run scripts/deploy.js --network sepolia    # public testnet
//
// Optional environment variables (.env):
//   CHECKER_ADDRESS   oracle account (default: second configured account)
//   SEED_DEMO=false   skip registering the demo members on a local chain
const fs = require("fs");
const path = require("path");
const hre = require("hardhat");
const { ethers, network } = hre;

const LOCAL_NETWORKS = ["hardhat", "localhost"];

async function main() {
  const signers = await ethers.getSigners();
  const [deployer] = signers;
  const isLocal = LOCAL_NETWORKS.includes(network.name);
  const { chainId } = await ethers.provider.getNetwork();

  // The oracle must be a different account from the regulator (enforced on chain)
  const checkerAddress = process.env.CHECKER_ADDRESS || signers[1]?.address;
  if (!checkerAddress) {
    throw new Error("Set CHECKER_ADDRESS or CHECKER_PRIVATE_KEY in .env: the Data Checker needs its own account");
  }

  console.log(`Network: ${network.name} (chainId ${chainId})`);
  console.log(`Deployer / regulator: ${deployer.address}`);

  // Step 1: RoleRegistry (deployer becomes the regulator)
  const roles = await ethers.deployContract("RoleRegistry", [deployer.address]);
  await roles.waitForDeployment();
  // Block where the system starts: event searches (history pages) begin here
  const deployBlock = (await roles.deploymentTransaction().wait()).blockNumber;
  console.log(`RoleRegistry        deployed to ${await roles.getAddress()}`);

  // Step 2: CertificateRegistry, pointing to RoleRegistry for permission checks
  const certs = await ethers.deployContract("CertificateRegistry", [await roles.getAddress()]);
  await certs.waitForDeployment();
  console.log(`CertificateRegistry deployed to ${await certs.getAddress()}`);

  // Step 3: Data Checker
  await (await roles.setDataChecker(checkerAddress)).wait();
  console.log(`Data Checker set to  ${checkerAddress}`);

  // Step 4: demo members on a local chain only (real members are added by the
  // regulator after off-chain verification, e.g. from the web interface)
  const members = {};
  if (isLocal && process.env.SEED_DEMO !== "false") {
    const [, , sunny, companyX, companyY, windy] = signers;
    await (await roles.registerProducer(sunny.address, "Sunny Farm", "MTR-1001", "Phoenix, AZ", 500)).wait();
    await (await roles.registerProducer(windy.address, "Windy Farm", "MTR-2002", "Flagstaff, AZ", 200)).wait();
    await (await roles.registerBuyer(companyX.address, "Company X")).wait();
    await (await roles.registerBuyer(companyY.address, "Company Y")).wait();
    Object.assign(members, {
      producers: { "Sunny Farm": sunny.address, "Windy Farm": windy.address },
      buyers: { "Company X": companyX.address, "Company Y": companyY.address },
    });
    console.log("Registered demo members: Sunny Farm, Windy Farm (producers), Company X, Company Y (buyers)");
  }

  // Step 5: save addresses and ABIs
  const deployment = {
    network: network.name,
    chainId: Number(chainId),
    deployedAt: new Date().toISOString(),
    deployBlock,
    regulator: deployer.address,
    dataChecker: checkerAddress,
    members,
    contracts: {
      RoleRegistry: {
        address: await roles.getAddress(),
        abi: (await hre.artifacts.readArtifact("RoleRegistry")).abi,
      },
      CertificateRegistry: {
        address: await certs.getAddress(),
        abi: (await hre.artifacts.readArtifact("CertificateRegistry")).abi,
      },
    },
  };

  const root = path.join(__dirname, "..");
  const outputs = [
    path.join(root, "deployments", `${network.name}.json`),
    path.join(root, "frontend", "deployment.json"),
  ];
  for (const file of outputs) {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, JSON.stringify(deployment, null, 2));
    console.log(`Saved ${path.relative(root, file)}`);
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
