// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import "@openzeppelin/contracts/access/AccessControl.sol";
import "./interfaces/IRoleRegistry.sol";

/**
 * @title RoleRegistry
 * @notice Stores the role of every account and enforces who can manage members.
 * @dev Built on OpenZeppelin AccessControl so role checks are audited and standard.
 *
 *      Design decisions:
 *      - PRODUCER, BUYER and CHECKER roles can only be changed through the
 *        dedicated functions below. The generic grantRole/revokeRole from
 *        AccessControl is blocked for them, because those functions would skip
 *        the extra data we store (producer details, buyer name, single checker).
 *      - REGULATOR_ROLE is still managed with grantRole/revokeRole by the admin,
 *        so more regulators can be added later.
 *      - An address may hold only one of PRODUCER / BUYER / CHECKER, and a
 *        regulator can hold none of them (separation of duties). So a farm can
 *        never approve or review its own readings.
 */
contract RoleRegistry is AccessControl, IRoleRegistry {
    // Role identifiers (hashes are the standard OpenZeppelin pattern)
    bytes32 public constant REGULATOR_ROLE = keccak256("REGULATOR_ROLE");
    bytes32 public constant PRODUCER_ROLE  = keccak256("PRODUCER_ROLE");
    bytes32 public constant BUYER_ROLE     = keccak256("BUYER_ROLE");
    bytes32 public constant CHECKER_ROLE   = keccak256("CHECKER_ROLE");

    // Producer details by address
    mapping(address => Producer) private _producers;

    // Buyer display names by address
    mapping(address => string) private _buyerNames;

    // Current Data Checker account (only one at a time)
    address public dataChecker;

    /**
     * @param regulator The first regulator account. It also becomes the admin
     *        that can grant REGULATOR_ROLE to more regulators later.
     */
    constructor(address regulator) {
        if (regulator == address(0)) revert ZeroAddress();
        _grantRole(DEFAULT_ADMIN_ROLE, regulator);
        _grantRole(REGULATOR_ROLE, regulator);
    }

    // ------------------------------------------------------------------
    // Membership management (REGULATOR only)
    // ------------------------------------------------------------------

    /// @inheritdoc IRoleRegistry
    function registerProducer(
        address producer,
        string calldata name,
        string calldata meterId,
        string calldata location,
        uint256 capacityKW
    ) external override onlyRole(REGULATOR_ROLE) {
        if (producer == address(0)) revert ZeroAddress();
        if (_producers[producer].status != ProducerStatus.None) revert ProducerAlreadyRegistered(producer);
        if (_holdsMemberRole(producer) || hasRole(REGULATOR_ROLE, producer)) revert RoleConflict(producer);
        _requireNonEmpty(name, "name");
        _requireNonEmpty(meterId, "meterId");
        _requireNonEmpty(location, "location");
        if (capacityKW == 0) revert InvalidCapacity();

        // Save the farm's details and mark it Active
        _producers[producer] = Producer({
            name: name,
            meterId: meterId,
            location: location,
            capacityKW: capacityKW,
            status: ProducerStatus.Active,
            registeredAt: block.timestamp
        });

        // Give the farm the PRODUCER role so it can submit readings
        _grantRole(PRODUCER_ROLE, producer);

        // Record the registration in the public audit trail
        emit ProducerRegistered(producer, name, meterId, capacityKW);
    }

    /// @inheritdoc IRoleRegistry
    function registerBuyer(address buyer, string calldata name)
        external override onlyRole(REGULATOR_ROLE)
    {
        if (buyer == address(0)) revert ZeroAddress();
        if (hasRole(BUYER_ROLE, buyer)) revert BuyerAlreadyRegistered(buyer);
        if (_holdsMemberRole(buyer) || hasRole(REGULATOR_ROLE, buyer)) revert RoleConflict(buyer);
        _requireNonEmpty(name, "name");

        // Save the company name and give it the BUYER role
        _buyerNames[buyer] = name;
        _grantRole(BUYER_ROLE, buyer);

        emit BuyerRegistered(buyer, name);
    }

    /// @inheritdoc IRoleRegistry
    function removeBuyer(address buyer, string calldata reason)
        external override onlyRole(REGULATOR_ROLE)
    {
        if (!hasRole(BUYER_ROLE, buyer)) revert NotABuyer(buyer);
        _requireNonEmpty(reason, "reason");

        // Removing the role stops new transfers TO this buyer. Certificates it
        // already owns stay with it (CertificateRegistry checks ownership, not role).
        _revokeRole(BUYER_ROLE, buyer);
        delete _buyerNames[buyer];

        emit BuyerRemoved(buyer, reason);
    }

    /// @inheritdoc IRoleRegistry
    function suspendProducer(address producer, string calldata reason)
        external override onlyRole(REGULATOR_ROLE)
    {
        if (_producers[producer].status != ProducerStatus.Active) revert ProducerNotActive(producer);
        _requireNonEmpty(reason, "reason");

        // Block new readings. The role is kept so old certificates stay linked to this farm.
        _producers[producer].status = ProducerStatus.Suspended;

        emit ProducerSuspended(producer, reason);
    }

    /// @inheritdoc IRoleRegistry
    function reinstateProducer(address producer) external override onlyRole(REGULATOR_ROLE) {
        if (_producers[producer].status != ProducerStatus.Suspended) revert ProducerNotSuspended(producer);

        // Allow the farm to submit readings again
        _producers[producer].status = ProducerStatus.Active;

        emit ProducerReinstated(producer);
    }

    /// @inheritdoc IRoleRegistry
    function setDataChecker(address checker) external override onlyRole(REGULATOR_ROLE) {
        if (checker == address(0)) revert ZeroAddress();
        if (checker == dataChecker) revert AlreadyDataChecker(checker);
        // The oracle must be independent of the accounts whose readings it judges
        if (_holdsMemberRole(checker) || hasRole(REGULATOR_ROLE, checker)) revert RoleConflict(checker);

        address oldChecker = dataChecker;

        // Only one Data Checker at a time: remove the role from the old account first
        if (oldChecker != address(0)) {
            _revokeRole(CHECKER_ROLE, oldChecker);
        }

        _grantRole(CHECKER_ROLE, checker);
        dataChecker = checker;

        emit DataCheckerUpdated(oldChecker, checker);
    }

    // ------------------------------------------------------------------
    // AccessControl overrides
    // ------------------------------------------------------------------

    /// @dev Blocks the generic grant for roles that carry extra state.
    function grantRole(bytes32 role, address account) public override onlyRole(getRoleAdmin(role)) {
        if (_isManagedRole(role)) revert UseDedicatedFunction(role);
        // A regulator may never also be a producer, buyer or the Data Checker
        if (role == REGULATOR_ROLE && _holdsMemberRole(account)) revert RoleConflict(account);
        _grantRole(role, account);
    }

    /// @dev Blocks the generic revoke for roles that carry extra state.
    function revokeRole(bytes32 role, address account) public override onlyRole(getRoleAdmin(role)) {
        if (_isManagedRole(role)) revert UseDedicatedFunction(role);
        _revokeRole(role, account);
    }

    /// @dev Members cannot drop a managed role themselves either; the regulator
    ///      must do it so the stored details stay consistent.
    function renounceRole(bytes32 role, address callerConfirmation) public override {
        if (_isManagedRole(role)) revert UseDedicatedFunction(role);
        super.renounceRole(role, callerConfirmation);
    }

    // ------------------------------------------------------------------
    // Read-only helpers
    // ------------------------------------------------------------------

    function isRegulator(address account) external view override returns (bool) {
        return hasRole(REGULATOR_ROLE, account);
    }

    /// @notice True only if the account is a producer AND not suspended.
    function isActiveProducer(address account) external view override returns (bool) {
        return hasRole(PRODUCER_ROLE, account)
            && _producers[account].status == ProducerStatus.Active;
    }

    function isBuyer(address account) external view override returns (bool) {
        return hasRole(BUYER_ROLE, account);
    }

    function isDataChecker(address account) external view override returns (bool) {
        return hasRole(CHECKER_ROLE, account);
    }

    function getProducer(address producer) external view override returns (Producer memory) {
        return _producers[producer];
    }

    function getBuyerName(address buyer) external view override returns (string memory) {
        return _buyerNames[buyer];
    }

    // ------------------------------------------------------------------
    // Internal helpers
    // ------------------------------------------------------------------

    function _isManagedRole(bytes32 role) private pure returns (bool) {
        return role == PRODUCER_ROLE || role == BUYER_ROLE || role == CHECKER_ROLE;
    }

    /// @dev True if the account is (or was) a producer, or is a buyer or the checker.
    ///      A suspended farm keeps its producer record, so the record is checked, not just the role.
    function _holdsMemberRole(address account) private view returns (bool) {
        return _producers[account].status != ProducerStatus.None
            || hasRole(BUYER_ROLE, account)
            || hasRole(CHECKER_ROLE, account);
    }

    function _requireNonEmpty(string calldata value, string memory field) private pure {
        if (bytes(value).length == 0) revert EmptyField(field);
    }

    // Future extension (noted in proposal): require 2 of 3 regulators to approve
    // membership changes, so no single regulator has full control.
}
