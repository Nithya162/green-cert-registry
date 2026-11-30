// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/**
 * @title ICertificateRegistry
 * @notice Interface for the contract that tracks every green energy certificate
 *         from the moment it is created until it is used (retired).
 *
 * Flow:
 *   1. A PRODUCER submits a generation reading (energy amount + hash of raw data).
 *   2. The off-chain Data Checker validates the raw data.
 *        - valid      -> CHECKER calls approveReading  -> certificates are issued
 *        - suspicious -> CHECKER calls flagReading     -> REGULATOR reviews it
 *   3. The owner can transfer certificates to a registered BUYER.
 *   4. The owner retires a certificate to claim the clean energy.
 *      A retired certificate can never be transferred or retired again,
 *      which prevents double counting.
 *
 * One certificate = 1 MWh (1000 kWh). Energy below 1 MWh is carried forward
 * in the producer's balance until enough is generated for the next certificate.
 */
interface ICertificateRegistry {
    // ------------------------------------------------------------------
    // Data types
    // ------------------------------------------------------------------

    /// @notice Where a submitted reading is in the validation process.
    enum ReadingStatus {
        Pending,   // submitted, waiting for the Data Checker
        Approved,  // passed checks, certificates issued
        Flagged,   // failed checks, waiting for regulator review
        Rejected   // regulator confirmed it was invalid
    }

    /// @notice A generation reading submitted by a producer.
    struct Reading {
        uint256 id;
        address producer;
        uint256 periodStart;  // start of the measured period (unix time)
        uint256 periodEnd;    // end of the measured period (unix time)
        uint256 energyKWh;    // energy the producer claims was generated
        bytes32 dataHash;     // keccak256 of the raw meter and sunlight data, proves data was not edited later
        ReadingStatus status;
        string flagReason;    // filled in by the Data Checker when a reading is flagged
    }

    /// @notice Lifecycle status of a certificate.
    enum CertificateStatus {
        Active,   // can be transferred or retired
        Retired   // used to claim clean energy, permanently locked
    }

    /// @notice One green energy certificate (1 MWh).
    struct Certificate {
        uint256 id;           // unique certificate number
        uint256 readingId;    // reading that produced this certificate
        address producer;     // farm that generated the energy
        address owner;        // current owner
        uint256 issuedAt;     // block timestamp of issuance
        CertificateStatus status;
        address retiredBy;    // who used the certificate (zero if still active)
        string retirementNote;// e.g. "FY2026 Scope 2 claim"
    }

    // ------------------------------------------------------------------
    // Errors
    // ------------------------------------------------------------------

    error ZeroAddress();
    /// @notice Caller does not hold the role the function requires.
    error Unauthorized(address caller);
    error EmptyField(string field);
    /// @notice periodEnd must be after periodStart and not in the future.
    error InvalidPeriod(uint256 periodStart, uint256 periodEnd);
    /// @notice The measured period is longer than MAX_PERIOD.
    error PeriodTooLong(uint256 duration, uint256 maxDuration);
    error ZeroEnergy();
    /// @notice A single reading may claim at most MAX_ENERGY_PER_READING_KWH.
    error EnergyAboveLimit(uint256 energyKWh, uint256 limitKWh);
    /// @notice Claimed energy is more than the farm's installed capacity could produce in the period.
    error ExceedsCapacity(uint256 energyKWh, uint256 maxPossibleKWh);
    error InvalidDataHash();
    error DuplicateDataHash(bytes32 dataHash);
    /// @notice The period overlaps (or comes before) the producer's previous reading.
    ///         Stops the same hours being claimed twice with different data.
    error OverlappingPeriod(uint256 periodStart, uint256 lastPeriodEnd);
    error ReadingNotFound(uint256 readingId);
    /// @notice The reading is not in the status the action needs.
    error InvalidReadingStatus(uint256 readingId, ReadingStatus current);
    /// @notice The producer behind the reading is suspended.
    error ProducerNotActive(address producer);
    error CertificateNotFound(uint256 certificateId);
    error NotCertificateOwner(uint256 certificateId, address caller);
    error CertificateAlreadyRetired(uint256 certificateId);
    error ReceiverNotBuyer(address receiver);
    error SelfTransfer();

    // ------------------------------------------------------------------
    // Events (form the public history of every certificate)
    // ------------------------------------------------------------------

    event ReadingSubmitted(uint256 indexed readingId, address indexed producer, uint256 energyKWh, bytes32 dataHash);
    event ReadingApproved(uint256 indexed readingId, uint256 certificatesIssued);
    event ReadingFlagged(uint256 indexed readingId, string reason);
    event FlaggedReadingReviewed(uint256 indexed readingId, bool approved, uint256 certificatesIssued);
    event CertificateIssued(uint256 indexed certificateId, uint256 indexed readingId, address indexed producer);
    event CertificateTransferred(uint256 indexed certificateId, address indexed from, address indexed to);
    event CertificateRetired(uint256 indexed certificateId, address indexed owner, string note);

    // ------------------------------------------------------------------
    // Producer actions
    // ------------------------------------------------------------------

    /// @notice Submits a generation reading for validation.
    /// @dev Only an ACTIVE PRODUCER, and only for itself. Reverts if the period is
    ///      invalid or in the future, the energy is zero or physically impossible
    ///      for the farm's capacity, the same dataHash was already submitted, or
    ///      the period overlaps the producer's previous reading (readings must
    ///      be submitted in time order).
    /// @return readingId ID of the new reading.
    function submitReading(
        uint256 periodStart,
        uint256 periodEnd,
        uint256 energyKWh,
        bytes32 dataHash
    ) external returns (uint256 readingId);

    // ------------------------------------------------------------------
    // Data Checker (oracle) actions
    // ------------------------------------------------------------------

    /// @notice Approves a reading that passed off-chain checks and issues certificates.
    /// @dev Only CHECKER. Reading must be Pending and its producer still active.
    ///      Adds energy to the producer's balance and issues one certificate per full 1000 kWh.
    function approveReading(uint256 readingId) external;

    /// @notice Flags a suspicious reading (e.g. power at night, output above capacity).
    /// @dev Only CHECKER. Reason must not be empty. No certificates are issued.
    function flagReading(uint256 readingId, string calldata reason) external;

    // ------------------------------------------------------------------
    // Regulator actions
    // ------------------------------------------------------------------

    /// @notice Final decision on a flagged reading after manual review.
    /// @dev Only REGULATOR. approve = true issues certificates, false marks it Rejected.
    function reviewFlaggedReading(uint256 readingId, bool approve) external;

    /// @notice Emergency stop: freezes every state-changing action.
    /// @dev Only REGULATOR. Lookups keep working while paused.
    function pause() external;

    /// @notice Lifts the emergency stop.
    function unpause() external;

    // ------------------------------------------------------------------
    // Owner actions
    // ------------------------------------------------------------------

    /// @notice Transfers a certificate to a registered buyer (a sale).
    /// @dev Only the current owner. Certificate must be Active. Receiver must be a BUYER.
    function transferCertificate(uint256 certificateId, address to) external;

    /// @notice Retires (uses) a certificate to claim the clean energy.
    /// @dev Only the current owner. Note must not be empty. After this the
    ///      certificate is locked forever.
    function retireCertificate(uint256 certificateId, string calldata note) external;

    // ------------------------------------------------------------------
    // Public lookups (anyone can verify)
    // ------------------------------------------------------------------

    function getReading(uint256 readingId) external view returns (Reading memory);
    function getCertificate(uint256 certificateId) external view returns (Certificate memory);
    function getCertificatesOf(address owner) external view returns (uint256[] memory);
    function getPendingEnergyKWh(address producer) external view returns (uint256);
    function totalCertificates() external view returns (uint256);
    function totalReadings() external view returns (uint256);
    function isDataHashUsed(bytes32 dataHash) external view returns (bool);
    function getLastPeriodEnd(address producer) external view returns (uint256);
}
