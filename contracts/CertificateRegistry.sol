// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import "@openzeppelin/contracts/utils/Pausable.sol";
import "./interfaces/ICertificateRegistry.sol";
import "./interfaces/IRoleRegistry.sol";

/**
 * @title CertificateRegistry
 * @notice Issues, transfers and retires green energy certificates.
 *         Every certificate has a unique ID and a full on-chain history,
 *         so the same certificate can never be claimed twice.
 * @dev All permission checks are delegated to RoleRegistry, so roles live in
 *      one place and this contract only holds readings and certificates.
 *
 *      Two layers of validation protect against false claims:
 *        1. On chain (this contract): cheap, objective checks that never need
 *           outside data, e.g. "a 500 kW farm cannot make 20 MWh in one day".
 *        2. Off chain (Data Checker): detailed checks against sunlight data that
 *           are too expensive or need data the chain does not have.
 */
contract CertificateRegistry is ICertificateRegistry, Pausable {
    /// @notice Energy covered by one certificate (1 MWh).
    uint256 public constant KWH_PER_CERTIFICATE = 1000;

    /// @notice Longest period one reading may cover. Keeps readings granular
    ///         enough for the Data Checker to verify hour by hour.
    uint256 public constant MAX_PERIOD = 31 days;

    /// @notice Most energy one reading may claim (100 MWh). Caps the number of
    ///         certificates minted in one transaction so the issuing loop can
    ///         never run out of gas: each certificate costs about 140k gas, so
    ///         100 certificates stay well under the 30M block gas limit.
    ///         Larger farms simply submit readings for shorter periods.
    uint256 public constant MAX_ENERGY_PER_READING_KWH = 100_000;

    /// @notice Allowed margin above nameplate capacity, in percent (105 = +5%).
    ///         Real panels can briefly exceed their rating on cold, bright days.
    uint256 public constant CAPACITY_MARGIN_PERCENT = 105;

    /// @notice Contract that tells us each account's role.
    IRoleRegistry public immutable roles;

    // Readings by ID (IDs start at 1)
    mapping(uint256 => Reading) private _readings;
    uint256 private _readingCount;

    // Certificates by ID (IDs start at 1)
    mapping(uint256 => Certificate) private _certificates;
    uint256 private _certificateCount;

    // Certificate IDs currently held by each owner (retired ones stay listed as proof of the claim)
    mapping(address => uint256[]) private _certificatesOf;

    // Leftover energy (below 1 MWh) waiting for the next certificate, per producer
    mapping(address => uint256) private _pendingEnergyKWh;

    // Raw-data hashes already submitted, blocks re-use of the same reading
    mapping(bytes32 => bool) private _usedDataHash;

    // End of each producer's latest reading period. A new reading must start at
    // or after it, so no hour can be claimed twice (even with different data).
    mapping(address => uint256) private _lastPeriodEnd;

    // ------------------------------------------------------------------
    // Access modifiers (each one asks RoleRegistry)
    // ------------------------------------------------------------------

    modifier onlyActiveProducer() {
        if (!roles.isActiveProducer(msg.sender)) revert Unauthorized(msg.sender);
        _;
    }

    modifier onlyDataChecker() {
        if (!roles.isDataChecker(msg.sender)) revert Unauthorized(msg.sender);
        _;
    }

    modifier onlyRegulator() {
        if (!roles.isRegulator(msg.sender)) revert Unauthorized(msg.sender);
        _;
    }

    /// @dev Unused storage slots look like a Pending reading, so check the ID is real.
    modifier readingExists(uint256 readingId) {
        if (readingId == 0 || readingId > _readingCount) revert ReadingNotFound(readingId);
        _;
    }

    modifier certificateExists(uint256 certificateId) {
        if (certificateId == 0 || certificateId > _certificateCount) revert CertificateNotFound(certificateId);
        _;
    }

    modifier onlyCertificateOwner(uint256 certificateId) {
        if (_certificates[certificateId].owner != msg.sender) revert NotCertificateOwner(certificateId, msg.sender);
        _;
    }

    constructor(address roleRegistry) {
        if (roleRegistry == address(0)) revert ZeroAddress();
        roles = IRoleRegistry(roleRegistry);
    }

    // ------------------------------------------------------------------
    // Producer actions
    // ------------------------------------------------------------------

    /// @inheritdoc ICertificateRegistry
    function submitReading(
        uint256 periodStart,
        uint256 periodEnd,
        uint256 energyKWh,
        bytes32 dataHash
    ) external override whenNotPaused onlyActiveProducer returns (uint256 readingId) {
        // --- Period: must be a real, finished time window
        if (periodEnd <= periodStart || periodEnd > block.timestamp) revert InvalidPeriod(periodStart, periodEnd);
        uint256 duration = periodEnd - periodStart;
        if (duration > MAX_PERIOD) revert PeriodTooLong(duration, MAX_PERIOD);

        // --- Energy: positive, bounded, and physically possible for this farm
        if (energyKWh == 0) revert ZeroEnergy();
        if (energyKWh > MAX_ENERGY_PER_READING_KWH) revert EnergyAboveLimit(energyKWh, MAX_ENERGY_PER_READING_KWH);
        uint256 maxPossible = _maxPossibleKWh(msg.sender, duration);
        if (energyKWh > maxPossible) revert ExceedsCapacity(energyKWh, maxPossible);

        // --- Data fingerprint: present and never seen before
        if (dataHash == bytes32(0)) revert InvalidDataHash();
        if (_usedDataHash[dataHash]) revert DuplicateDataHash(dataHash);

        // --- Time order: no overlap with this producer's previous reading
        uint256 lastEnd = _lastPeriodEnd[msg.sender];
        if (periodStart < lastEnd) revert OverlappingPeriod(periodStart, lastEnd);

        // Remember this fingerprint and period so neither can be used again
        _usedDataHash[dataHash] = true;
        _lastPeriodEnd[msg.sender] = periodEnd;

        // Create the reading. It waits as Pending until the Data Checker decides.
        readingId = ++_readingCount;
        _readings[readingId] = Reading({
            id: readingId,
            producer: msg.sender,
            periodStart: periodStart,
            periodEnd: periodEnd,
            energyKWh: energyKWh,
            dataHash: dataHash,
            status: ReadingStatus.Pending,
            flagReason: ""
        });

        emit ReadingSubmitted(readingId, msg.sender, energyKWh, dataHash);
    }

    // ------------------------------------------------------------------
    // Data Checker (oracle) actions
    // ------------------------------------------------------------------

    /// @inheritdoc ICertificateRegistry
    function approveReading(uint256 readingId)
        external override whenNotPaused onlyDataChecker readingExists(readingId)
    {
        Reading storage reading = _readings[readingId];
        _requireStatus(readingId, ReadingStatus.Pending);
        // A farm suspended for fraud must not receive certificates for readings still in the queue
        if (!roles.isActiveProducer(reading.producer)) revert ProducerNotActive(reading.producer);

        reading.status = ReadingStatus.Approved;
        uint256 issued = _issueCertificates(readingId);

        emit ReadingApproved(readingId, issued);
    }

    /// @inheritdoc ICertificateRegistry
    function flagReading(uint256 readingId, string calldata reason)
        external override whenNotPaused onlyDataChecker readingExists(readingId)
    {
        _requireStatus(readingId, ReadingStatus.Pending);
        if (bytes(reason).length == 0) revert EmptyField("reason");

        // No certificates are created. The regulator will review this reading.
        _readings[readingId].status = ReadingStatus.Flagged;
        _readings[readingId].flagReason = reason;

        emit ReadingFlagged(readingId, reason);
    }

    // ------------------------------------------------------------------
    // Regulator actions
    // ------------------------------------------------------------------

    /// @inheritdoc ICertificateRegistry
    function reviewFlaggedReading(uint256 readingId, bool approve)
        external override whenNotPaused onlyRegulator readingExists(readingId)
    {
        Reading storage reading = _readings[readingId];
        _requireStatus(readingId, ReadingStatus.Flagged);

        uint256 issued;
        if (approve) {
            // Regulator decided the reading is genuine after all.
            // Same rule as approveReading: suspended farms get nothing.
            if (!roles.isActiveProducer(reading.producer)) revert ProducerNotActive(reading.producer);
            reading.status = ReadingStatus.Approved;
            issued = _issueCertificates(readingId);
        } else {
            // Regulator confirmed it was fake: no certificates, ever
            reading.status = ReadingStatus.Rejected;
        }

        emit FlaggedReadingReviewed(readingId, approve, issued);
    }

    /// @inheritdoc ICertificateRegistry
    function pause() external override onlyRegulator {
        _pause();
    }

    /// @inheritdoc ICertificateRegistry
    function unpause() external override onlyRegulator {
        _unpause();
    }

    // ------------------------------------------------------------------
    // Owner actions
    // ------------------------------------------------------------------

    /// @inheritdoc ICertificateRegistry
    function transferCertificate(uint256 certificateId, address to)
        external override whenNotPaused certificateExists(certificateId) onlyCertificateOwner(certificateId)
    {
        if (_certificates[certificateId].status != CertificateStatus.Active) revert CertificateAlreadyRetired(certificateId);
        if (to == msg.sender) revert SelfTransfer();
        if (!roles.isBuyer(to)) revert ReceiverNotBuyer(to);

        // Change the owner and move the certificate between the two owners' lists
        _certificates[certificateId].owner = to;
        _removeFromOwner(msg.sender, certificateId);
        _certificatesOf[to].push(certificateId);

        emit CertificateTransferred(certificateId, msg.sender, to);
    }

    /// @inheritdoc ICertificateRegistry
    function retireCertificate(uint256 certificateId, string calldata note)
        external override whenNotPaused certificateExists(certificateId) onlyCertificateOwner(certificateId)
    {
        Certificate storage cert = _certificates[certificateId];
        if (cert.status != CertificateStatus.Active) revert CertificateAlreadyRetired(certificateId);
        if (bytes(note).length == 0) revert EmptyField("note");

        // Lock the certificate forever. This is what stops double counting:
        // every transfer and retire call checks that the status is still Active.
        cert.status = CertificateStatus.Retired;
        cert.retiredBy = msg.sender;
        cert.retirementNote = note;

        emit CertificateRetired(certificateId, msg.sender, note);
    }

    // ------------------------------------------------------------------
    // Public lookups
    // ------------------------------------------------------------------

    function getReading(uint256 readingId)
        external view override readingExists(readingId) returns (Reading memory)
    {
        return _readings[readingId];
    }

    function getCertificate(uint256 certificateId)
        external view override certificateExists(certificateId) returns (Certificate memory)
    {
        return _certificates[certificateId];
    }

    function getCertificatesOf(address owner) external view override returns (uint256[] memory) {
        return _certificatesOf[owner];
    }

    function getPendingEnergyKWh(address producer) external view override returns (uint256) {
        return _pendingEnergyKWh[producer];
    }

    function totalCertificates() external view override returns (uint256) {
        return _certificateCount;
    }

    function totalReadings() external view override returns (uint256) {
        return _readingCount;
    }

    function isDataHashUsed(bytes32 dataHash) external view override returns (bool) {
        return _usedDataHash[dataHash];
    }

    function getLastPeriodEnd(address producer) external view override returns (uint256) {
        return _lastPeriodEnd[producer];
    }

    // ------------------------------------------------------------------
    // Internal logic
    // ------------------------------------------------------------------

    /**
     * @dev Most energy the farm could physically produce in `duration` seconds:
     *      capacity (kW) x hours x margin. Computed as
     *      capacityKW * duration * margin% / (3600 * 100) so we never divide
     *      before multiplying (no rounding loss).
     */
    function _maxPossibleKWh(address producer, uint256 duration) internal view returns (uint256) {
        uint256 capacityKW = roles.getProducer(producer).capacityKW;
        return (capacityKW * duration * CAPACITY_MARGIN_PERCENT) / (3600 * 100);
    }

    function _requireStatus(uint256 readingId, ReadingStatus expected) internal view {
        ReadingStatus current = _readings[readingId].status;
        if (current != expected) revert InvalidReadingStatus(readingId, current);
    }

    /**
     * @dev Adds the reading's energy to the producer's pending balance and
     *      issues one certificate for every full 1000 kWh. The remainder stays
     *      in the balance for the next reading.
     *      Example: balance 300 kWh + new reading 2500 kWh = 2800 kWh
     *               -> 2 certificates issued, 800 kWh carried forward.
     *      The loop is bounded: energy <= MAX_ENERGY_PER_READING_KWH and the
     *      carried balance < 1000, so at most 100 certificates per call.
     */
    function _issueCertificates(uint256 readingId) internal returns (uint256 issued) {
        Reading storage reading = _readings[readingId];
        address producer = reading.producer;

        // Add the new energy to whatever was left over from earlier readings
        uint256 balance = _pendingEnergyKWh[producer] + reading.energyKWh;

        // One certificate for every full 1000 kWh
        issued = balance / KWH_PER_CERTIFICATE;

        // Keep the remainder (less than 1000 kWh) for the next reading
        _pendingEnergyKWh[producer] = balance % KWH_PER_CERTIFICATE;

        for (uint256 i = 0; i < issued; i++) {
            uint256 certId = ++_certificateCount;
            _certificates[certId] = Certificate({
                id: certId,
                readingId: readingId,
                producer: producer,
                owner: producer,          // the farm owns its certificates first
                issuedAt: block.timestamp,
                status: CertificateStatus.Active,
                retiredBy: address(0),
                retirementNote: ""
            });
            _certificatesOf[producer].push(certId);

            emit CertificateIssued(certId, readingId, producer);
        }
    }

    /// @dev Removes a certificate ID from an owner's list (swap with last, then pop).
    function _removeFromOwner(address owner, uint256 certificateId) internal {
        uint256[] storage list = _certificatesOf[owner];
        for (uint256 i = 0; i < list.length; i++) {
            if (list[i] == certificateId) {
                list[i] = list[list.length - 1];
                list.pop();
                return;
            }
        }
    }
}
