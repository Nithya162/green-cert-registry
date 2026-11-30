// Tests for RoleRegistry: membership, role checks, separation of duties.
const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture } = require("@nomicfoundation/hardhat-toolbox/network-helpers");
const { deployFixture, ProducerStatus, CAPACITY_KW } = require("./helpers");

describe("RoleRegistry", function () {
  // ------------------------------------------------------------------
  describe("Deployment", function () {
    it("makes the deployer-chosen account regulator and admin", async function () {
      const { roles, regulator } = await loadFixture(deployFixture);
      expect(await roles.isRegulator(regulator.address)).to.equal(true);
      expect(await roles.hasRole(await roles.DEFAULT_ADMIN_ROLE(), regulator.address)).to.equal(true);
    });

    it("rejects the zero address as first regulator", async function () {
      const factory = await ethers.getContractFactory("RoleRegistry");
      await expect(factory.deploy(ethers.ZeroAddress)).to.be.revertedWithCustomError(factory, "ZeroAddress");
    });
  });

  // ------------------------------------------------------------------
  describe("registerProducer", function () {
    it("stores the farm details and grants the producer role", async function () {
      const { roles, producer } = await loadFixture(deployFixture);
      const p = await roles.getProducer(producer.address);
      expect(p.name).to.equal("Sunny Farm");
      expect(p.meterId).to.equal("MTR-1001");
      expect(p.location).to.equal("Phoenix, AZ");
      expect(p.capacityKW).to.equal(CAPACITY_KW);
      expect(p.status).to.equal(ProducerStatus.Active);
      expect(p.registeredAt).to.be.greaterThan(0);
      expect(await roles.isActiveProducer(producer.address)).to.equal(true);
    });

    it("emits ProducerRegistered", async function () {
      const { roles, outsider } = await loadFixture(deployFixture);
      await expect(roles.registerProducer(outsider.address, "New Farm", "MTR-9", "Tucson, AZ", 100))
        .to.emit(roles, "ProducerRegistered")
        .withArgs(outsider.address, "New Farm", "MTR-9", 100);
    });

    it("can only be called by a regulator", async function () {
      const { roles, producer, outsider } = await loadFixture(deployFixture);
      await expect(roles.connect(producer).registerProducer(outsider.address, "X", "M", "L", 1))
        .to.be.revertedWithCustomError(roles, "AccessControlUnauthorizedAccount")
        .withArgs(producer.address, await roles.REGULATOR_ROLE());
    });

    it("rejects the zero address", async function () {
      const { roles } = await loadFixture(deployFixture);
      await expect(roles.registerProducer(ethers.ZeroAddress, "X", "M", "L", 1))
        .to.be.revertedWithCustomError(roles, "ZeroAddress");
    });

    it("rejects a producer that is already registered", async function () {
      const { roles, producer } = await loadFixture(deployFixture);
      await expect(roles.registerProducer(producer.address, "Again", "M", "L", 1))
        .to.be.revertedWithCustomError(roles, "ProducerAlreadyRegistered")
        .withArgs(producer.address);
    });

    it("rejects a suspended producer being registered again", async function () {
      const { roles, producer } = await loadFixture(deployFixture);
      await roles.suspendProducer(producer.address, "fraud");
      await expect(roles.registerProducer(producer.address, "Fresh start", "M", "L", 1))
        .to.be.revertedWithCustomError(roles, "ProducerAlreadyRegistered");
    });

    it("rejects zero capacity", async function () {
      const { roles, outsider } = await loadFixture(deployFixture);
      await expect(roles.registerProducer(outsider.address, "X", "M", "L", 0))
        .to.be.revertedWithCustomError(roles, "InvalidCapacity");
    });

    for (const [field, args] of [
      ["name", ["", "M", "L"]],
      ["meterId", ["X", "", "L"]],
      ["location", ["X", "M", ""]],
    ]) {
      it(`rejects an empty ${field}`, async function () {
        const { roles, outsider } = await loadFixture(deployFixture);
        await expect(roles.registerProducer(outsider.address, ...args, 10))
          .to.be.revertedWithCustomError(roles, "EmptyField")
          .withArgs(field);
      });
    }
  });

  // ------------------------------------------------------------------
  describe("registerBuyer / removeBuyer", function () {
    it("registers a buyer with its name", async function () {
      const { roles, buyer } = await loadFixture(deployFixture);
      expect(await roles.isBuyer(buyer.address)).to.equal(true);
      expect(await roles.getBuyerName(buyer.address)).to.equal("Company X");
    });

    it("emits BuyerRegistered", async function () {
      const { roles, outsider } = await loadFixture(deployFixture);
      await expect(roles.registerBuyer(outsider.address, "Company Z"))
        .to.emit(roles, "BuyerRegistered").withArgs(outsider.address, "Company Z");
    });

    it("rejects non-regulators, zero address, duplicates and empty names", async function () {
      const { roles, buyer, outsider } = await loadFixture(deployFixture);
      await expect(roles.connect(outsider).registerBuyer(outsider.address, "Me"))
        .to.be.revertedWithCustomError(roles, "AccessControlUnauthorizedAccount");
      await expect(roles.registerBuyer(ethers.ZeroAddress, "Z"))
        .to.be.revertedWithCustomError(roles, "ZeroAddress");
      await expect(roles.registerBuyer(buyer.address, "Again"))
        .to.be.revertedWithCustomError(roles, "BuyerAlreadyRegistered").withArgs(buyer.address);
      await expect(roles.registerBuyer(outsider.address, ""))
        .to.be.revertedWithCustomError(roles, "EmptyField").withArgs("name");
    });

    it("removes a buyer and emits BuyerRemoved", async function () {
      const { roles, buyer } = await loadFixture(deployFixture);
      await expect(roles.removeBuyer(buyer.address, "licence expired"))
        .to.emit(roles, "BuyerRemoved").withArgs(buyer.address, "licence expired");
      expect(await roles.isBuyer(buyer.address)).to.equal(false);
      expect(await roles.getBuyerName(buyer.address)).to.equal("");
    });

    it("lets a removed buyer be registered again later", async function () {
      const { roles, buyer } = await loadFixture(deployFixture);
      await roles.removeBuyer(buyer.address, "licence expired");
      await roles.registerBuyer(buyer.address, "Company X (renewed)");
      expect(await roles.isBuyer(buyer.address)).to.equal(true);
    });

    it("rejects removing a non-buyer, an empty reason, or a non-regulator caller", async function () {
      const { roles, buyer, outsider } = await loadFixture(deployFixture);
      await expect(roles.removeBuyer(outsider.address, "x"))
        .to.be.revertedWithCustomError(roles, "NotABuyer").withArgs(outsider.address);
      await expect(roles.removeBuyer(buyer.address, ""))
        .to.be.revertedWithCustomError(roles, "EmptyField").withArgs("reason");
      await expect(roles.connect(outsider).removeBuyer(buyer.address, "x"))
        .to.be.revertedWithCustomError(roles, "AccessControlUnauthorizedAccount");
    });
  });

  // ------------------------------------------------------------------
  describe("suspendProducer / reinstateProducer", function () {
    it("suspends and reinstates a producer with events", async function () {
      const { roles, producer } = await loadFixture(deployFixture);

      await expect(roles.suspendProducer(producer.address, "fake data"))
        .to.emit(roles, "ProducerSuspended").withArgs(producer.address, "fake data");
      expect(await roles.isActiveProducer(producer.address)).to.equal(false);
      expect((await roles.getProducer(producer.address)).status).to.equal(ProducerStatus.Suspended);
      // The role is kept so history stays linked to the farm
      expect(await roles.hasRole(await roles.PRODUCER_ROLE(), producer.address)).to.equal(true);

      await expect(roles.reinstateProducer(producer.address))
        .to.emit(roles, "ProducerReinstated").withArgs(producer.address);
      expect(await roles.isActiveProducer(producer.address)).to.equal(true);
    });

    it("rejects suspending a producer that is not active", async function () {
      const { roles, producer, outsider } = await loadFixture(deployFixture);
      await expect(roles.suspendProducer(outsider.address, "x"))
        .to.be.revertedWithCustomError(roles, "ProducerNotActive").withArgs(outsider.address);
      await roles.suspendProducer(producer.address, "x");
      await expect(roles.suspendProducer(producer.address, "again"))
        .to.be.revertedWithCustomError(roles, "ProducerNotActive");
    });

    it("rejects suspending without a reason", async function () {
      const { roles, producer } = await loadFixture(deployFixture);
      await expect(roles.suspendProducer(producer.address, ""))
        .to.be.revertedWithCustomError(roles, "EmptyField").withArgs("reason");
    });

    it("rejects reinstating a producer that is not suspended", async function () {
      const { roles, producer } = await loadFixture(deployFixture);
      await expect(roles.reinstateProducer(producer.address))
        .to.be.revertedWithCustomError(roles, "ProducerNotSuspended").withArgs(producer.address);
    });

    it("can only be called by a regulator", async function () {
      const { roles, producer, buyer } = await loadFixture(deployFixture);
      await expect(roles.connect(buyer).suspendProducer(producer.address, "x"))
        .to.be.revertedWithCustomError(roles, "AccessControlUnauthorizedAccount");
      await roles.suspendProducer(producer.address, "x");
      await expect(roles.connect(producer).reinstateProducer(producer.address))
        .to.be.revertedWithCustomError(roles, "AccessControlUnauthorizedAccount");
    });
  });

  // ------------------------------------------------------------------
  describe("setDataChecker", function () {
    it("replaces the old checker and moves the role", async function () {
      const { roles, checker, outsider } = await loadFixture(deployFixture);
      await expect(roles.setDataChecker(outsider.address))
        .to.emit(roles, "DataCheckerUpdated").withArgs(checker.address, outsider.address);
      expect(await roles.dataChecker()).to.equal(outsider.address);
      expect(await roles.isDataChecker(outsider.address)).to.equal(true);
      expect(await roles.isDataChecker(checker.address)).to.equal(false);
    });

    it("emits the zero address as old checker on first set", async function () {
      const [regulator, checker] = await ethers.getSigners();
      const roles = await ethers.deployContract("RoleRegistry", [regulator.address]);
      await expect(roles.setDataChecker(checker.address))
        .to.emit(roles, "DataCheckerUpdated").withArgs(ethers.ZeroAddress, checker.address);
    });

    it("rejects zero address, the same checker, and non-regulators", async function () {
      const { roles, checker, outsider } = await loadFixture(deployFixture);
      await expect(roles.setDataChecker(ethers.ZeroAddress)).to.be.revertedWithCustomError(roles, "ZeroAddress");
      await expect(roles.setDataChecker(checker.address))
        .to.be.revertedWithCustomError(roles, "AlreadyDataChecker").withArgs(checker.address);
      await expect(roles.connect(outsider).setDataChecker(outsider.address))
        .to.be.revertedWithCustomError(roles, "AccessControlUnauthorizedAccount");
    });
  });

  // ------------------------------------------------------------------
  describe("Separation of duties", function () {
    it("a producer cannot become the Data Checker (no self-approval)", async function () {
      const { roles, producer } = await loadFixture(deployFixture);
      await expect(roles.setDataChecker(producer.address))
        .to.be.revertedWithCustomError(roles, "RoleConflict").withArgs(producer.address);
    });

    it("a suspended producer still cannot become the Data Checker or a buyer", async function () {
      const { roles, producer } = await loadFixture(deployFixture);
      await roles.suspendProducer(producer.address, "x");
      await expect(roles.setDataChecker(producer.address)).to.be.revertedWithCustomError(roles, "RoleConflict");
      await expect(roles.registerBuyer(producer.address, "X")).to.be.revertedWithCustomError(roles, "RoleConflict");
    });

    it("buyers and producers cannot hold each other's role", async function () {
      const { roles, producer, buyer } = await loadFixture(deployFixture);
      await expect(roles.registerProducer(buyer.address, "X", "M", "L", 1))
        .to.be.revertedWithCustomError(roles, "RoleConflict");
      await expect(roles.registerBuyer(producer.address, "X"))
        .to.be.revertedWithCustomError(roles, "RoleConflict");
    });

    it("the Data Checker cannot be a producer or buyer", async function () {
      const { roles, checker } = await loadFixture(deployFixture);
      await expect(roles.registerProducer(checker.address, "X", "M", "L", 1))
        .to.be.revertedWithCustomError(roles, "RoleConflict");
      await expect(roles.registerBuyer(checker.address, "X"))
        .to.be.revertedWithCustomError(roles, "RoleConflict");
    });

    it("a regulator cannot be a producer, buyer or Data Checker", async function () {
      const { roles, regulator } = await loadFixture(deployFixture);
      await expect(roles.registerProducer(regulator.address, "X", "M", "L", 1))
        .to.be.revertedWithCustomError(roles, "RoleConflict");
      await expect(roles.registerBuyer(regulator.address, "X"))
        .to.be.revertedWithCustomError(roles, "RoleConflict");
      await expect(roles.setDataChecker(regulator.address))
        .to.be.revertedWithCustomError(roles, "RoleConflict");
    });

    it("a member cannot be promoted to regulator", async function () {
      const { roles, producer, checker } = await loadFixture(deployFixture);
      const REGULATOR = await roles.REGULATOR_ROLE();
      await expect(roles.grantRole(REGULATOR, producer.address)).to.be.revertedWithCustomError(roles, "RoleConflict");
      await expect(roles.grantRole(REGULATOR, checker.address)).to.be.revertedWithCustomError(roles, "RoleConflict");
    });
  });

  // ------------------------------------------------------------------
  describe("AccessControl overrides", function () {
    it("blocks generic grant/revoke/renounce for managed roles", async function () {
      const { roles, producer, buyer, outsider } = await loadFixture(deployFixture);
      for (const roleName of ["PRODUCER_ROLE", "BUYER_ROLE", "CHECKER_ROLE"]) {
        const role = await roles[roleName]();
        await expect(roles.grantRole(role, outsider.address))
          .to.be.revertedWithCustomError(roles, "UseDedicatedFunction").withArgs(role);
        await expect(roles.revokeRole(role, producer.address))
          .to.be.revertedWithCustomError(roles, "UseDedicatedFunction");
      }
      await expect(roles.connect(buyer).renounceRole(await roles.BUYER_ROLE(), buyer.address))
        .to.be.revertedWithCustomError(roles, "UseDedicatedFunction");
    });

    it("still allows the admin to add and remove extra regulators", async function () {
      const { roles, outsider } = await loadFixture(deployFixture);
      const REGULATOR = await roles.REGULATOR_ROLE();
      await roles.grantRole(REGULATOR, outsider.address);
      expect(await roles.isRegulator(outsider.address)).to.equal(true);
      await roles.revokeRole(REGULATOR, outsider.address);
      expect(await roles.isRegulator(outsider.address)).to.equal(false);
    });

    it("lets a regulator renounce its own regulator role", async function () {
      const { roles, regulator } = await loadFixture(deployFixture);
      await roles.renounceRole(await roles.REGULATOR_ROLE(), regulator.address);
      expect(await roles.isRegulator(regulator.address)).to.equal(false);
    });

    it("only the admin can grant the regulator role", async function () {
      const { roles, outsider } = await loadFixture(deployFixture);
      await expect(roles.connect(outsider).grantRole(await roles.REGULATOR_ROLE(), outsider.address))
        .to.be.revertedWithCustomError(roles, "AccessControlUnauthorizedAccount");
      await expect(roles.connect(outsider).revokeRole(await roles.REGULATOR_ROLE(), outsider.address))
        .to.be.revertedWithCustomError(roles, "AccessControlUnauthorizedAccount");
    });
  });
});
