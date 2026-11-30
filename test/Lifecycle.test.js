// End-to-end scenario across both contracts and every stakeholder,
// mirroring the story in scripts/demo.js but with assertions.
const { expect } = require("chai");
const { loadFixture } = require("@nomicfoundation/hardhat-toolbox/network-helpers");
const { ReadingStatus, CertificateStatus, deployFixture, submit } = require("./helpers");

describe("Full certificate lifecycle", function () {
  it("regulator -> producer -> checker -> buyer -> public, with fraud handled", async function () {
    const { roles, certs, regulator, checker, producer, buyer, buyer2, outsider } = await loadFixture(deployFixture);

    // Producer reports 2.5 MWh, checker approves -> 2 certificates + 500 kWh carried
    const honest = await submit(certs, producer, 2500);
    await certs.connect(checker).approveReading(honest);
    expect(await certs.getCertificatesOf(producer.address)).to.deep.equal([1n, 2n]);

    // Producer sells both certificates to Company X, which resells one to Company Y
    await certs.connect(producer).transferCertificate(1, buyer.address);
    await certs.connect(producer).transferCertificate(2, buyer.address);
    await certs.connect(buyer).transferCertificate(2, buyer2.address);

    // Both companies retire (claim) their certificate
    await certs.connect(buyer).retireCertificate(1, "Company X FY2026 claim");
    await certs.connect(buyer2).retireCertificate(2, "Company Y FY2026 claim");

    // Double counting is impossible: nobody can move or reuse a retired certificate
    await expect(certs.connect(buyer).retireCertificate(1, "again")).to.be.revertedWithCustomError(certs, "CertificateAlreadyRetired");
    await expect(certs.connect(buyer).transferCertificate(1, buyer2.address)).to.be.revertedWithCustomError(certs, "CertificateAlreadyRetired");
    await expect(certs.connect(producer).transferCertificate(1, buyer2.address)).to.be.revertedWithCustomError(certs, "NotCertificateOwner");

    // A suspicious reading is flagged, rejected by the regulator, and the farm suspended
    const shady = await submit(certs, producer, 3000);
    await certs.connect(checker).flagReading(shady, "Power reported with zero sunlight");
    await certs.connect(regulator).reviewFlaggedReading(shady, false);
    await roles.suspendProducer(producer.address, "Submitted implausible data");
    await expect(submit(certs, producer, 100)).to.be.revertedWithCustomError(certs, "Unauthorized");

    // Anyone can audit the full history from the public lookups and events
    const auditor = certs.connect(outsider);
    expect((await auditor.getReading(honest)).status).to.equal(ReadingStatus.Approved);
    expect((await auditor.getReading(shady)).status).to.equal(ReadingStatus.Rejected);
    const cert2 = await auditor.getCertificate(2);
    expect(cert2.status).to.equal(CertificateStatus.Retired);
    expect(cert2.retiredBy).to.equal(buyer2.address);
    expect(cert2.producer).to.equal(producer.address);

    const transfers = await certs.queryFilter(certs.filters.CertificateTransferred(2n));
    expect(transfers.map((e) => [e.args.from, e.args.to])).to.deep.equal([
      [producer.address, buyer.address],
      [buyer.address, buyer2.address],
    ]);
    expect(await certs.totalCertificates()).to.equal(2);
    expect(await certs.getPendingEnergyKWh(producer.address)).to.equal(500);
  });
});
