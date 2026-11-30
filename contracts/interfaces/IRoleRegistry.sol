// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/**
 * @title IRoleRegistry
 * @notice Interface for the contract that decides WHO is allowed to do WHAT.
 *
 * Roles in the system:
 *   - REGULATOR : the energy authority. Adds, suspends and reinstates members,
 *                 removes buyers, sets the Data Checker, and reviews readings
 *                 flagged by the Data Checker.
 *   - PRODUCER  : a registered solar or wind farm. Can submit generation readings
 *                 for its own farm only.
 *   - BUYER     : a company that buys and retires (uses) certificates.
 *   - CHECKER   : the off-chain Data Checker service (oracle). The only account
 *                 that can approve readings so certificates get issued.
 *
 * Joining the system: a farm or company applies off chain, the regulator verifies
 * its documents (licence, meter ID), and then calls registerProducer or registerBuyer.
 * Nobody can give themselves a role.
 *
 * Separation of duties: an address can hold at most ONE of PRODUCER, BUYER or
 * CHECKER, and a regulator can hold none of them. This stops, for example,
 * a farm from approving its own readings.
 */
interface IRoleRegistry {
    // ------------------------------------------------------------------
    // Data types
    // ------------------------------------------------------------------

    /// @notice Lifecycle status of a registered producer.
    enum ProducerStatus {
        None,       // never registered
        Active,     // allowed to submit readings
        Suspended   // blocked from submitting new readings (old records stay on chain)
    }

    /// @notice Details stored for each registered producer.
    struct Producer {
        string name;          // farm name, e.g. "Sunny Solar Farm"
        string meterId;       // ID of the verified generation meter
        string location;      // site location, used by the Data Checker for sunlight checks
        uint256 capacityKW;   // installed capacity, used to catch impossible readings
        ProducerStatus status;
        uint256 registeredAt; // block timestamp of registration
    }

    // ------------------------------------------------------------------
    // Errors (custom errors are cheaper than revert strings and easy to test)
    // ------------------------------------------------------------------

    /// @notice An address argument was the zero address.
    error ZeroAddress();
    /// @notice A required text field (named in `field`) was empty.
    error EmptyField(string field);
    /// @notice Installed capacity must be greater than zero.
    error InvalidCapacity();
    /// @notice The producer address is already registered.
    error ProducerAlreadyRegistered(address producer);
    /// @notice The buyer address is already registered.
    error BuyerAlreadyRegistered(address buyer);
    /// @notice The address is not a registered buyer.
    error NotABuyer(address account);
    /// @notice The producer is not in the Active state.
    error ProducerNotActive(address producer);
    /// @notice The producer is not in the Suspended state.
    error ProducerNotSuspended(address producer);
    /// @notice The address already holds a conflicting role (separation of duties).
    error RoleConflict(address account);
    /// @notice The given account is already the Data Checker.
    error AlreadyDataChecker(address account);
    /// @notice Producer, buyer and checker roles must be managed through the
    ///         dedicated functions, not the generic AccessControl grant/revoke.
    error UseDedicatedFunction(bytes32 role);

    // ------------------------------------------------------------------
    // Events (form the public audit trail of membership changes)
    // ------------------------------------------------------------------

    event ProducerRegistered(address indexed producer, string name, string meterId, uint256 capacityKW);
    event BuyerRegistered(address indexed buyer, string name);
    event BuyerRemoved(address indexed buyer, string reason);
    event ProducerSuspended(address indexed producer, string reason);
    event ProducerReinstated(address indexed producer);
    event DataCheckerUpdated(address indexed oldChecker, address indexed newChecker);

    // ------------------------------------------------------------------
    // Membership management (REGULATOR only)
    // ------------------------------------------------------------------

    /// @notice Registers a verified farm as a producer.
    /// @dev Only REGULATOR. Reverts if the address is already registered,
    ///      holds another role, or any field is empty.
    function registerProducer(
        address producer,
        string calldata name,
        string calldata meterId,
        string calldata location,
        uint256 capacityKW
    ) external;

    /// @notice Registers a verified company as a buyer.
    /// @dev Only REGULATOR.
    function registerBuyer(address buyer, string calldata name) external;

    /// @notice Removes a buyer, e.g. after its licence expires.
    /// @dev Only REGULATOR. The buyer keeps (and can still retire) certificates
    ///      it already owns, but can no longer receive new ones.
    function removeBuyer(address buyer, string calldata reason) external;

    /// @notice Blocks a producer from submitting new readings, e.g. after fake data.
    /// @dev Only REGULATOR. Existing certificates are NOT deleted.
    function suspendProducer(address producer, string calldata reason) external;

    /// @notice Lets a suspended producer submit readings again.
    /// @dev Only REGULATOR.
    function reinstateProducer(address producer) external;

    /// @notice Sets the account of the off-chain Data Checker (oracle).
    /// @dev Only REGULATOR. Removes the CHECKER role from the old account.
    function setDataChecker(address checker) external;

    // ------------------------------------------------------------------
    // Read-only helpers (used by CertificateRegistry and the web interface)
    // ------------------------------------------------------------------

    function isRegulator(address account) external view returns (bool);
    function isActiveProducer(address account) external view returns (bool);
    function isBuyer(address account) external view returns (bool);
    function isDataChecker(address account) external view returns (bool);
    function getProducer(address producer) external view returns (Producer memory);
    function getBuyerName(address buyer) external view returns (string memory);
}
