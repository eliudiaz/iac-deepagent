"""Domain exceptions for the IaC deep agent."""


class IacDeepAgentError(Exception):
    """Base error for recoverable and unrecoverable agent failures."""


class SimulatedCrash(IacDeepAgentError):
    """Raised to emulate a process crash after a stack apply."""


class PolicyBlocked(IacDeepAgentError):
    """Raised when policy review rejects a plan."""


class ApprovalRejected(IacDeepAgentError):
    """Raised when a human rejects the planned change."""


class CheckpointBackendError(IacDeepAgentError):
    """Raised when a checkpoint backend cannot be opened."""


class StackExecutionError(IacDeepAgentError):
    """Raised when a stack plan, apply, verify, or rollback step fails."""
