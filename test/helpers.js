// Shared test setup.
//
// deployFixture() deploys both contracts and registers one member of every
// role. Tests call it through loadFixture(), which snapshots the chain after
// the first run and restores the snapshot for every later test, so each test
// starts from the same clean state quickly.
const { ethers } = require("hardhat");
const { time } = require("@nomicfoundation/hardhat-toolbox/network-helpers");

const HOUR = 3600;
const DAY = 24 * HOUR;
const CAPACITY_KW = 500; // Sunny Farm's installed capacity

// Enum values from ICertificateRegistry / IRoleRegistry
const ReadingStatus = { Pending: 0n, Approved: 1n, Flagged: 2n, Rejected: 3n };
const CertificateStatus = { Active: 0n, Retired: 1n };
const ProducerStatus = { None: 0n, Active: 1n, Suspended: 2n };

/** Fingerprint of raw data, computed the same way as the Data Checker. */
function dataHash(text) {
  return ethers.keccak256(ethers.toUtf8Bytes(text));
}

async function deployFixture() {
  const [regulator, checker, producer, buyer, buyer2, producer2, outsider] = await ethers.getSigners();

  const roles = await ethers.deployContract("RoleRegistry", [regulator.address]);
  const certs = await ethers.deployContract("CertificateRegistry", [await roles.getAddress()]);

  await roles.registerProducer(producer.address, "Sunny Farm", "MTR-1001", "Phoenix, AZ", CAPACITY_KW);
  await roles.registerProducer(producer2.address, "Windy Farm", "MTR-2002", "Flagstaff, AZ", 200);
  await roles.registerBuyer(buyer.address, "Company X");
  await roles.registerBuyer(buyer2.address, "Company Y");
  await roles.setDataChecker(checker.address);

  // A finished one-day period that ends one hour before "now"
  const now = await time.latest();
  const periodEnd = now - HOUR;
  const periodStart = periodEnd - DAY;

  return { roles, certs, regulator, checker, producer, producer2, buyer, buyer2, outsider, periodStart, periodEnd };
}

/**
 * Submits a reading from `producer` and returns its ID.
 * Each call uses a unique tag so the data hash never repeats by accident.
 */
let counter = 0;
async function submit(certs, producer, energyKWh, { start, end, tag } = {}) {
  let periodStart = start;
  let periodEnd = end;
  if (periodStart === undefined) {
    // Next day-long period right after this producer's previous reading
    // (readings must not overlap). Move chain time forward if that day has
    // not finished yet.
    const lastEnd = Number(await certs.getLastPeriodEnd(producer.address));
    const now = await time.latest();
    periodStart = lastEnd > 0 ? lastEnd : now - DAY - HOUR;
    periodEnd = periodStart + DAY;
    if (periodEnd > now) await time.increaseTo(periodEnd + HOUR);
  }
  const hash = dataHash(tag ?? `reading-${++counter}`);
  await certs.connect(producer).submitReading(periodStart, periodEnd, energyKWh, hash);
  return await certs.totalReadings();
}

/** Submits and approves a reading in one step, returns the reading ID. */
async function submitAndApprove(certs, producer, checker, energyKWh) {
  const id = await submit(certs, producer, energyKWh);
  await certs.connect(checker).approveReading(id);
  return id;
}

module.exports = {
  HOUR, DAY, CAPACITY_KW,
  ReadingStatus, CertificateStatus, ProducerStatus,
  dataHash, deployFixture, submit, submitAndApprove,
};
