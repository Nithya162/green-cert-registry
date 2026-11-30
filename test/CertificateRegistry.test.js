// Tests for CertificateRegistry: readings, issuing, transfer, retire, pause.
const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture, time } = require("@nomicfoundation/hardhat-toolbox/network-helpers");
const {
  HOUR, DAY, CAPACITY_KW, ReadingStatus, CertificateStatus,
  dataHash, deployFixture, submit, submitAndApprove,
} = require("./helpers");

describe("CertificateRegistry", function () {
  // ------------------------------------------------------------------
  describe("Deployment", function () {
    it("links to the RoleRegistry and starts empty", async function () {
      const { roles, certs } = await loadFixture(deployFixture);
      expect(await certs.roles()).to.equal(await roles.getAddress());
      expect(await certs.totalReadings()).to.equal(0);
      expect(await certs.totalCertificates()).to.equal(0);
      expect(await certs.KWH_PER_CERTIFICATE()).to.equal(1000);
    });

    it("rejects the zero address for RoleRegistry", async function () {
      const factory = await ethers.getContractFactory("CertificateRegistry");
      await expect(factory.deploy(ethers.ZeroAddress)).to.be.revertedWithCustomError(factory, "ZeroAddress");
    });
  });

  // ------------------------------------------------------------------
  describe("submitReading", function () {
    it("stores a Pending reading and emits ReadingSubmitted", async function () {
      const { certs, producer, periodStart, periodEnd } = await loadFixture(deployFixture);
      const hash = dataHash("day-1");
      await expect(certs.connect(producer).submitReading(periodStart, periodEnd, 2500, hash))
        .to.emit(certs, "ReadingSubmitted").withArgs(1, producer.address, 2500, hash);

      const r = await certs.getReading(1);
      expect(r.id).to.equal(1);
      expect(r.producer).to.equal(producer.address);
      expect(r.periodStart).to.equal(periodStart);
      expect(r.periodEnd).to.equal(periodEnd);
      expect(r.energyKWh).to.equal(2500);
      expect(r.dataHash).to.equal(hash);
      expect(r.status).to.equal(ReadingStatus.Pending);
      expect(await certs.isDataHashUsed(hash)).to.equal(true);
      expect(await certs.totalReadings()).to.equal(1);
    });

    it("only an active producer can submit", async function () {
      const { roles, certs, producer, buyer, checker, regulator, outsider, periodStart, periodEnd } =
        await loadFixture(deployFixture);
      for (const account of [buyer, checker, regulator, outsider]) {
        await expect(certs.connect(account).submitReading(periodStart, periodEnd, 100, dataHash(account.address)))
          .to.be.revertedWithCustomError(certs, "Unauthorized").withArgs(account.address);
      }
      await roles.suspendProducer(producer.address, "fraud");
      await expect(certs.connect(producer).submitReading(periodStart, periodEnd, 100, dataHash("s")))
        .to.be.revertedWithCustomError(certs, "Unauthorized");
    });

    it("rejects a period where end is not after start", async function () {
      const { certs, producer, periodStart } = await loadFixture(deployFixture);
      await expect(certs.connect(producer).submitReading(periodStart, periodStart, 100, dataHash("a")))
        .to.be.revertedWithCustomError(certs, "InvalidPeriod").withArgs(periodStart, periodStart);
      await expect(certs.connect(producer).submitReading(periodStart, periodStart - 1, 100, dataHash("b")))
        .to.be.revertedWithCustomError(certs, "InvalidPeriod");
    });

    it("rejects a period that ends in the future", async function () {
      const { certs, producer } = await loadFixture(deployFixture);
      const now = await time.latest();
      await expect(certs.connect(producer).submitReading(now, now + DAY, 100, dataHash("future")))
        .to.be.revertedWithCustomError(certs, "InvalidPeriod");
    });

    it("rejects a period longer than 31 days, accepts exactly 31 days", async function () {
      const { certs, producer, periodEnd } = await loadFixture(deployFixture);
      const max = Number(await certs.MAX_PERIOD());
      await expect(certs.connect(producer).submitReading(periodEnd - max - 1, periodEnd, 100, dataHash("long")))
        .to.be.revertedWithCustomError(certs, "PeriodTooLong").withArgs(max + 1, max);
      await expect(certs.connect(producer).submitReading(periodEnd - max, periodEnd, 100, dataHash("ok")))
        .to.emit(certs, "ReadingSubmitted");
    });

    it("rejects zero energy", async function () {
      const { certs, producer, periodStart, periodEnd } = await loadFixture(deployFixture);
      await expect(certs.connect(producer).submitReading(periodStart, periodEnd, 0, dataHash("zero")))
        .to.be.revertedWithCustomError(certs, "ZeroEnergy");
    });

    it("rejects energy above the farm's physical capacity, accepts exactly the limit", async function () {
      const { certs, producer, periodStart, periodEnd } = await loadFixture(deployFixture);
      // 500 kW x 24 h x 105% = 12,600 kWh
      const limit = (CAPACITY_KW * 24 * 105) / 100;
      await expect(certs.connect(producer).submitReading(periodStart, periodEnd, limit + 1, dataHash("over")))
        .to.be.revertedWithCustomError(certs, "ExceedsCapacity").withArgs(limit + 1, limit);
      await expect(certs.connect(producer).submitReading(periodStart, periodEnd, limit, dataHash("max")))
        .to.emit(certs, "ReadingSubmitted");
    });

    it("rejects energy above the per-reading cap even for a huge farm", async function () {
      const { roles, certs, outsider, periodEnd } = await loadFixture(deployFixture);
      await roles.registerProducer(outsider.address, "Mega Farm", "MTR-X", "Desert", 1_000_000);
      const cap = await certs.MAX_ENERGY_PER_READING_KWH();
      await expect(certs.connect(outsider).submitReading(periodEnd - DAY, periodEnd, cap + 1n, dataHash("mega")))
        .to.be.revertedWithCustomError(certs, "EnergyAboveLimit").withArgs(cap + 1n, cap);
    });

    it("rejects an empty data hash", async function () {
      const { certs, producer, periodStart, periodEnd } = await loadFixture(deployFixture);
      await expect(certs.connect(producer).submitReading(periodStart, periodEnd, 100, ethers.ZeroHash))
        .to.be.revertedWithCustomError(certs, "InvalidDataHash");
    });

    it("rejects a period that overlaps the producer's previous reading", async function () {
      const { certs, producer, producer2, periodStart, periodEnd } = await loadFixture(deployFixture);
      await certs.connect(producer).submitReading(periodStart, periodEnd, 1000, dataHash("honest"));
      expect(await certs.getLastPeriodEnd(producer.address)).to.equal(periodEnd);
      // Same day again with different (doctored) data: would double count the energy
      await expect(certs.connect(producer).submitReading(periodStart, periodEnd, 1000, dataHash("doctored")))
        .to.be.revertedWithCustomError(certs, "OverlappingPeriod").withArgs(periodStart, periodEnd);
      // Partial overlap and going back in time are blocked too
      await expect(certs.connect(producer).submitReading(periodEnd - 1, periodEnd + 1800, 10, dataHash("partial")))
        .to.be.revertedWithCustomError(certs, "OverlappingPeriod");
      // Another farm may report the same hours (it is a different meter)
      await expect(certs.connect(producer2).submitReading(periodStart, periodEnd, 1000, dataHash("windy")))
        .to.emit(certs, "ReadingSubmitted");
    });

    it("accepts a reading that starts exactly when the previous one ended", async function () {
      const { certs, producer, periodEnd } = await loadFixture(deployFixture);
      const half = periodEnd - 12 * HOUR;
      await certs.connect(producer).submitReading(half - 12 * HOUR, half, 100, dataHash("morning"));
      await expect(certs.connect(producer).submitReading(half, periodEnd, 100, dataHash("afternoon")))
        .to.emit(certs, "ReadingSubmitted");
    });

    it("rejects the same data hash twice, even from another producer", async function () {
      const { certs, producer, producer2, periodStart, periodEnd } = await loadFixture(deployFixture);
      const hash = dataHash("same");
      await certs.connect(producer).submitReading(periodStart, periodEnd, 100, hash);
      await expect(certs.connect(producer).submitReading(periodStart, periodEnd, 100, hash))
        .to.be.revertedWithCustomError(certs, "DuplicateDataHash").withArgs(hash);
      await expect(certs.connect(producer2).submitReading(periodStart, periodEnd, 100, hash))
        .to.be.revertedWithCustomError(certs, "DuplicateDataHash");
    });
  });

  // ------------------------------------------------------------------
  describe("approveReading and certificate issuing", function () {
    it("issues one certificate per full 1000 kWh and carries the rest forward", async function () {
      const { certs, producer, checker } = await loadFixture(deployFixture);
      const id = await submit(certs, producer, 2500);
      await expect(certs.connect(checker).approveReading(id))
        .to.emit(certs, "ReadingApproved").withArgs(id, 2)
        .and.to.emit(certs, "CertificateIssued").withArgs(1, id, producer.address)
        .and.to.emit(certs, "CertificateIssued").withArgs(2, id, producer.address);

      expect((await certs.getReading(id)).status).to.equal(ReadingStatus.Approved);
      expect(await certs.totalCertificates()).to.equal(2);
      expect(await certs.getPendingEnergyKWh(producer.address)).to.equal(500);
      expect(await certs.getCertificatesOf(producer.address)).to.deep.equal([1n, 2n]);

      const c = await certs.getCertificate(1);
      expect(c.id).to.equal(1);
      expect(c.readingId).to.equal(id);
      expect(c.producer).to.equal(producer.address);
      expect(c.owner).to.equal(producer.address);
      expect(c.status).to.equal(CertificateStatus.Active);
      expect(c.retiredBy).to.equal(ethers.ZeroAddress);
    });

    it("combines the carried balance with the next reading", async function () {
      const { certs, producer, checker } = await loadFixture(deployFixture);
      await submitAndApprove(certs, producer, checker, 2500); // 2 certs, 500 left
      const id = await submit(certs, producer, 700);          // 500 + 700 = 1200
      await expect(certs.connect(checker).approveReading(id)).to.emit(certs, "ReadingApproved").withArgs(id, 1);
      expect(await certs.totalCertificates()).to.equal(3);
      expect(await certs.getPendingEnergyKWh(producer.address)).to.equal(200);
    });

    it("issues no certificate for less than 1 MWh but keeps the energy", async function () {
      const { certs, producer, checker } = await loadFixture(deployFixture);
      const id = await submit(certs, producer, 999);
      await expect(certs.connect(checker).approveReading(id))
        .to.emit(certs, "ReadingApproved").withArgs(id, 0)
        .and.not.to.emit(certs, "CertificateIssued");
      expect(await certs.getPendingEnergyKWh(producer.address)).to.equal(999);
    });

    it("keeps each producer's carried balance separate", async function () {
      const { certs, producer, producer2, checker } = await loadFixture(deployFixture);
      await submitAndApprove(certs, producer, checker, 600);
      await submitAndApprove(certs, producer2, checker, 600);
      expect(await certs.getPendingEnergyKWh(producer.address)).to.equal(600);
      expect(await certs.getPendingEnergyKWh(producer2.address)).to.equal(600);
      expect(await certs.totalCertificates()).to.equal(0);
    });

    it("only the Data Checker can approve", async function () {
      const { certs, producer, regulator, buyer } = await loadFixture(deployFixture);
      const id = await submit(certs, producer, 1000);
      for (const account of [producer, regulator, buyer]) {
        await expect(certs.connect(account).approveReading(id))
          .to.be.revertedWithCustomError(certs, "Unauthorized").withArgs(account.address);
      }
    });

    it("a replaced Data Checker can no longer approve", async function () {
      const { roles, certs, producer, checker, outsider } = await loadFixture(deployFixture);
      const id = await submit(certs, producer, 1000);
      await roles.setDataChecker(outsider.address);
      await expect(certs.connect(checker).approveReading(id)).to.be.revertedWithCustomError(certs, "Unauthorized");
      await expect(certs.connect(outsider).approveReading(id)).to.emit(certs, "ReadingApproved");
    });

    it("rejects unknown reading IDs", async function () {
      const { certs, checker } = await loadFixture(deployFixture);
      await expect(certs.connect(checker).approveReading(0))
        .to.be.revertedWithCustomError(certs, "ReadingNotFound").withArgs(0);
      await expect(certs.connect(checker).approveReading(99))
        .to.be.revertedWithCustomError(certs, "ReadingNotFound").withArgs(99);
    });

    it("cannot approve the same reading twice (no double issuing)", async function () {
      const { certs, producer, checker } = await loadFixture(deployFixture);
      const id = await submitAndApprove(certs, producer, checker, 1000);
      await expect(certs.connect(checker).approveReading(id))
        .to.be.revertedWithCustomError(certs, "InvalidReadingStatus").withArgs(id, ReadingStatus.Approved);
      expect(await certs.totalCertificates()).to.equal(1);
    });

    it("cannot approve a reading whose producer was suspended meanwhile", async function () {
      const { roles, certs, producer, checker } = await loadFixture(deployFixture);
      const id = await submit(certs, producer, 1000);
      await roles.suspendProducer(producer.address, "fraud elsewhere");
      await expect(certs.connect(checker).approveReading(id))
        .to.be.revertedWithCustomError(certs, "ProducerNotActive").withArgs(producer.address);
      await roles.reinstateProducer(producer.address);
      await expect(certs.connect(checker).approveReading(id)).to.emit(certs, "ReadingApproved");
    });

    it("issues 100 certificates for the largest allowed reading within the block gas limit", async function () {
      const { roles, certs, checker, outsider } = await loadFixture(deployFixture);
      await roles.registerProducer(outsider.address, "Mega Farm", "MTR-X", "Desert", 100_000);
      const now = await time.latest();
      const cap = await certs.MAX_ENERGY_PER_READING_KWH();
      await certs.connect(outsider).submitReading(now - 10 * DAY, now - HOUR, cap, dataHash("biggest"));
      const tx = await certs.connect(checker).approveReading(1);
      const receipt = await tx.wait();
      expect(await certs.totalCertificates()).to.equal(100);
      console.log(`        gas for 100 certificates: ${receipt.gasUsed}`);
      expect(receipt.gasUsed).to.be.lessThan(30_000_000n); // Ethereum block gas limit
    });
  });

  // ------------------------------------------------------------------
  describe("flagReading and regulator review", function () {
    it("flags a reading with a reason and issues nothing", async function () {
      const { certs, producer, checker } = await loadFixture(deployFixture);
      const id = await submit(certs, producer, 3000);
      await expect(certs.connect(checker).flagReading(id, "Power at night"))
        .to.emit(certs, "ReadingFlagged").withArgs(id, "Power at night");
      const r = await certs.getReading(id);
      expect(r.status).to.equal(ReadingStatus.Flagged);
      expect(r.flagReason).to.equal("Power at night");
      expect(await certs.totalCertificates()).to.equal(0);
    });

    it("rejects a flag without a reason, by a non-checker, or on a non-pending reading", async function () {
      const { certs, producer, checker, regulator } = await loadFixture(deployFixture);
      const id = await submit(certs, producer, 3000);
      await expect(certs.connect(checker).flagReading(id, ""))
        .to.be.revertedWithCustomError(certs, "EmptyField").withArgs("reason");
      await expect(certs.connect(regulator).flagReading(id, "x"))
        .to.be.revertedWithCustomError(certs, "Unauthorized");
      await expect(certs.connect(checker).flagReading(99, "x"))
        .to.be.revertedWithCustomError(certs, "ReadingNotFound");
      await certs.connect(checker).approveReading(id);
      await expect(certs.connect(checker).flagReading(id, "too late"))
        .to.be.revertedWithCustomError(certs, "InvalidReadingStatus").withArgs(id, ReadingStatus.Approved);
    });

    it("a flagged reading cannot be approved by the checker directly", async function () {
      const { certs, producer, checker } = await loadFixture(deployFixture);
      const id = await submit(certs, producer, 3000);
      await certs.connect(checker).flagReading(id, "suspicious");
      await expect(certs.connect(checker).approveReading(id))
        .to.be.revertedWithCustomError(certs, "InvalidReadingStatus").withArgs(id, ReadingStatus.Flagged);
    });

    it("regulator rejection marks it Rejected for good", async function () {
      const { certs, producer, checker, regulator } = await loadFixture(deployFixture);
      const id = await submit(certs, producer, 3000);
      await certs.connect(checker).flagReading(id, "suspicious");
      await expect(certs.connect(regulator).reviewFlaggedReading(id, false))
        .to.emit(certs, "FlaggedReadingReviewed").withArgs(id, false, 0);
      expect((await certs.getReading(id)).status).to.equal(ReadingStatus.Rejected);
      expect(await certs.totalCertificates()).to.equal(0);
      expect(await certs.getPendingEnergyKWh(producer.address)).to.equal(0);
      await expect(certs.connect(regulator).reviewFlaggedReading(id, true))
        .to.be.revertedWithCustomError(certs, "InvalidReadingStatus").withArgs(id, ReadingStatus.Rejected);
    });

    it("regulator approval issues certificates after all", async function () {
      const { certs, producer, checker, regulator } = await loadFixture(deployFixture);
      const id = await submit(certs, producer, 3000);
      await certs.connect(checker).flagReading(id, "unusual but genuine");
      await expect(certs.connect(regulator).reviewFlaggedReading(id, true))
        .to.emit(certs, "FlaggedReadingReviewed").withArgs(id, true, 3);
      expect((await certs.getReading(id)).status).to.equal(ReadingStatus.Approved);
      expect(await certs.totalCertificates()).to.equal(3);
    });

    it("regulator cannot approve a flagged reading of a suspended producer, but can reject it", async function () {
      const { roles, certs, producer, checker, regulator } = await loadFixture(deployFixture);
      const id = await submit(certs, producer, 3000);
      await certs.connect(checker).flagReading(id, "suspicious");
      await roles.suspendProducer(producer.address, "fraud");
      await expect(certs.connect(regulator).reviewFlaggedReading(id, true))
        .to.be.revertedWithCustomError(certs, "ProducerNotActive");
      await expect(certs.connect(regulator).reviewFlaggedReading(id, false))
        .to.emit(certs, "FlaggedReadingReviewed");
    });

    it("only a regulator can review, and only flagged readings", async function () {
      const { certs, producer, checker, regulator } = await loadFixture(deployFixture);
      const id = await submit(certs, producer, 3000);
      await expect(certs.connect(regulator).reviewFlaggedReading(id, true))
        .to.be.revertedWithCustomError(certs, "InvalidReadingStatus").withArgs(id, ReadingStatus.Pending);
      await certs.connect(checker).flagReading(id, "suspicious");
      for (const account of [checker, producer]) {
        await expect(certs.connect(account).reviewFlaggedReading(id, true))
          .to.be.revertedWithCustomError(certs, "Unauthorized");
      }
      await expect(certs.connect(regulator).reviewFlaggedReading(42, true))
        .to.be.revertedWithCustomError(certs, "ReadingNotFound");
    });
  });

  // ------------------------------------------------------------------
  describe("transferCertificate", function () {
    async function withCertificates() {
      const f = await loadFixture(deployFixture);
      await submitAndApprove(f.certs, f.producer, f.checker, 3000); // certificates 1, 2, 3
      return f;
    }

    it("moves the certificate to a buyer and updates both lists", async function () {
      const { certs, producer, buyer } = await withCertificates();
      await expect(certs.connect(producer).transferCertificate(1, buyer.address))
        .to.emit(certs, "CertificateTransferred").withArgs(1, producer.address, buyer.address);
      expect((await certs.getCertificate(1)).owner).to.equal(buyer.address);
      expect(await certs.getCertificatesOf(buyer.address)).to.deep.equal([1n]);
      // swap-and-pop: certificate 3 takes the freed slot
      expect(await certs.getCertificatesOf(producer.address)).to.deep.equal([3n, 2n]);
    });

    it("lets a buyer resell to another buyer", async function () {
      const { certs, producer, buyer, buyer2 } = await withCertificates();
      await certs.connect(producer).transferCertificate(2, buyer.address);
      await certs.connect(buyer).transferCertificate(2, buyer2.address);
      expect((await certs.getCertificate(2)).owner).to.equal(buyer2.address);
      expect(await certs.getCertificatesOf(buyer.address)).to.deep.equal([]);
    });

    it("only the owner can transfer", async function () {
      const { certs, buyer, buyer2, regulator } = await withCertificates();
      for (const account of [buyer, regulator]) {
        await expect(certs.connect(account).transferCertificate(1, buyer2.address))
          .to.be.revertedWithCustomError(certs, "NotCertificateOwner").withArgs(1, account.address);
      }
    });

    it("only to a registered buyer, never to yourself", async function () {
      const { certs, roles, producer, producer2, buyer, outsider, checker } = await withCertificates();
      for (const to of [outsider, producer2, checker]) {
        await expect(certs.connect(producer).transferCertificate(1, to.address))
          .to.be.revertedWithCustomError(certs, "ReceiverNotBuyer").withArgs(to.address);
      }
      await expect(certs.connect(producer).transferCertificate(1, ethers.ZeroAddress))
        .to.be.revertedWithCustomError(certs, "ReceiverNotBuyer");

      await certs.connect(producer).transferCertificate(1, buyer.address);
      await expect(certs.connect(buyer).transferCertificate(1, buyer.address))
        .to.be.revertedWithCustomError(certs, "SelfTransfer");

      // A removed buyer can no longer receive certificates
      await roles.removeBuyer(buyer.address, "licence expired");
      await expect(certs.connect(producer).transferCertificate(2, buyer.address))
        .to.be.revertedWithCustomError(certs, "ReceiverNotBuyer");
    });

    it("rejects unknown certificate IDs", async function () {
      const { certs, producer, buyer } = await withCertificates();
      await expect(certs.connect(producer).transferCertificate(0, buyer.address))
        .to.be.revertedWithCustomError(certs, "CertificateNotFound").withArgs(0);
      await expect(certs.connect(producer).transferCertificate(4, buyer.address))
        .to.be.revertedWithCustomError(certs, "CertificateNotFound").withArgs(4);
    });

    it("a retired certificate cannot be transferred", async function () {
      const { certs, producer, buyer } = await withCertificates();
      await certs.connect(producer).retireCertificate(1, "own use");
      await expect(certs.connect(producer).transferCertificate(1, buyer.address))
        .to.be.revertedWithCustomError(certs, "CertificateAlreadyRetired").withArgs(1);
    });
  });

  // ------------------------------------------------------------------
  describe("retireCertificate", function () {
    it("locks the certificate with who retired it and why", async function () {
      const { certs, producer, checker, buyer } = await loadFixture(deployFixture);
      await submitAndApprove(certs, producer, checker, 1000);
      await certs.connect(producer).transferCertificate(1, buyer.address);
      await expect(certs.connect(buyer).retireCertificate(1, "FY2026 Scope 2 claim"))
        .to.emit(certs, "CertificateRetired").withArgs(1, buyer.address, "FY2026 Scope 2 claim");
      const c = await certs.getCertificate(1);
      expect(c.status).to.equal(CertificateStatus.Retired);
      expect(c.retiredBy).to.equal(buyer.address);
      expect(c.retirementNote).to.equal("FY2026 Scope 2 claim");
      // Still listed for the owner as proof of the claim
      expect(await certs.getCertificatesOf(buyer.address)).to.deep.equal([1n]);
    });

    it("cannot be retired twice (no double counting)", async function () {
      const { certs, producer, checker } = await loadFixture(deployFixture);
      await submitAndApprove(certs, producer, checker, 1000);
      await certs.connect(producer).retireCertificate(1, "claim");
      await expect(certs.connect(producer).retireCertificate(1, "claim again"))
        .to.be.revertedWithCustomError(certs, "CertificateAlreadyRetired").withArgs(1);
    });

    it("only the owner can retire, with a non-empty note, on an existing certificate", async function () {
      const { certs, producer, checker, buyer } = await loadFixture(deployFixture);
      await submitAndApprove(certs, producer, checker, 1000);
      await expect(certs.connect(buyer).retireCertificate(1, "steal"))
        .to.be.revertedWithCustomError(certs, "NotCertificateOwner").withArgs(1, buyer.address);
      await expect(certs.connect(producer).retireCertificate(1, ""))
        .to.be.revertedWithCustomError(certs, "EmptyField").withArgs("note");
      await expect(certs.connect(producer).retireCertificate(7, "x"))
        .to.be.revertedWithCustomError(certs, "CertificateNotFound").withArgs(7);
    });

    it("a removed buyer can still retire certificates it already owns", async function () {
      const { roles, certs, producer, checker, buyer } = await loadFixture(deployFixture);
      await submitAndApprove(certs, producer, checker, 1000);
      await certs.connect(producer).transferCertificate(1, buyer.address);
      await roles.removeBuyer(buyer.address, "leaving the market");
      await expect(certs.connect(buyer).retireCertificate(1, "final claim")).to.emit(certs, "CertificateRetired");
    });
  });

  // ------------------------------------------------------------------
  describe("Public lookups", function () {
    it("revert for readings and certificates that do not exist", async function () {
      const { certs } = await loadFixture(deployFixture);
      await expect(certs.getReading(1)).to.be.revertedWithCustomError(certs, "ReadingNotFound").withArgs(1);
      await expect(certs.getCertificate(1)).to.be.revertedWithCustomError(certs, "CertificateNotFound").withArgs(1);
    });

    it("can be called by anyone", async function () {
      const { certs, producer, checker, outsider } = await loadFixture(deployFixture);
      await submitAndApprove(certs, producer, checker, 1000);
      const asOutsider = certs.connect(outsider);
      expect((await asOutsider.getReading(1)).energyKWh).to.equal(1000);
      expect((await asOutsider.getCertificate(1)).owner).to.equal(producer.address);
      expect(await asOutsider.getCertificatesOf(producer.address)).to.deep.equal([1n]);
    });
  });

  // ------------------------------------------------------------------
  describe("Emergency pause", function () {
    it("only a regulator can pause and unpause", async function () {
      const { certs, regulator, producer } = await loadFixture(deployFixture);
      await expect(certs.connect(producer).pause()).to.be.revertedWithCustomError(certs, "Unauthorized");
      await expect(certs.connect(regulator).pause()).to.emit(certs, "Paused").withArgs(regulator.address);
      expect(await certs.paused()).to.equal(true);
      await expect(certs.connect(producer).unpause()).to.be.revertedWithCustomError(certs, "Unauthorized");
      await expect(certs.connect(regulator).unpause()).to.emit(certs, "Unpaused");
      expect(await certs.paused()).to.equal(false);
    });

    it("blocks every state change while paused but keeps lookups working", async function () {
      const { certs, regulator, producer, checker, buyer } = await loadFixture(deployFixture);
      await submitAndApprove(certs, producer, checker, 2000);     // certs 1, 2
      const flagged = await submit(certs, producer, 1000);
      await certs.connect(checker).flagReading(flagged, "check");
      const pending = await submit(certs, producer, 1000);

      await certs.connect(regulator).pause();
      const now = await time.latest();
      const blocked = [
        certs.connect(producer).submitReading(now - DAY, now - HOUR, 100, dataHash("paused")),
        certs.connect(checker).approveReading(pending),
        certs.connect(checker).flagReading(pending, "x"),
        certs.connect(regulator).reviewFlaggedReading(flagged, true),
        certs.connect(producer).transferCertificate(1, buyer.address),
        certs.connect(producer).retireCertificate(2, "x"),
      ];
      for (const call of blocked) {
        await expect(call).to.be.revertedWithCustomError(certs, "EnforcedPause");
      }
      expect((await certs.getCertificate(1)).owner).to.equal(producer.address);

      await certs.connect(regulator).unpause();
      await expect(certs.connect(producer).transferCertificate(1, buyer.address)).to.emit(certs, "CertificateTransferred");
    });
  });
});
