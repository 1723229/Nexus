"""MCP errors."""

from ..common.exceptions import PermissionDeniedError, ResourceExistsError, ResourceNotFoundError, ValidationError


class McpServerNotFoundError(ResourceNotFoundError):
    """No such server, or one the caller may not know exists.

    A server nobody the caller shares a scope with can see answers this rather than 403, so an id is
    not a way to learn that somebody else's server is there.
    """

    public_detail = "The requested MCP server was not found."


class McpBindingNotFoundError(ResourceNotFoundError):
    """No such binding in this scope."""

    public_detail = "The requested MCP binding was not found."


class McpNameTakenError(ResourceExistsError):
    """Another server in the same scope already holds that name."""

    public_detail = "An MCP server with this name already exists in this scope."


class NotAllowedToChangeMcpServerError(PermissionDeniedError):
    """Only the server's creator or an administrator may change or delete its definition."""

    public_detail = "Only the creator of this MCP server or an administrator may change it."


class McpInvalidChangeError(ValidationError):
    """A change that does not fit the server it is for, such as a url for a command."""

    public_detail = "That change does not fit this kind of MCP server."


class McpProjectScopeDeferredError(ValidationError):
    """The project scope is not offered yet."""

    public_detail = "MCP servers cannot be put in force for a project yet; use the global or your own scope."


class ScopedCredentialCannotWriteMcpError(PermissionDeniedError):
    """A credential narrowed to a scope may read MCP servers but not define or change them."""

    public_detail = "A scoped credential cannot change MCP servers; sign in to do that."


class McpSecretsUnreadableError(ValidationError):
    """The sealed values of a server do not open under this deployment's key."""

    public_detail = "The stored secret values of this MCP server can no longer be read; set them again."


class McpNotTestableError(ValidationError):
    """A server that cannot be tested from the API."""

    public_detail = "Only a remote MCP server can be tested here; a command server runs in a sandbox."


class GlobalMcpAdminOnlyError(PermissionDeniedError):
    """Only an administrator may put a server in force for everybody."""

    public_detail = "Only an administrator may bind an MCP server globally."


class UnsafeMcpUrlError(ValidationError):
    """The address of a remote MCP server is one this API will not connect to."""

    public_detail = "That address cannot be tested: it must be a public http or https URL."
