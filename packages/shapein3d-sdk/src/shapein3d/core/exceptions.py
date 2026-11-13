"""Exception hierarchy for the ShapeIn3D SDK.

Every exception the SDK raises on purpose derives from ShapeIn3DError, so
applications can catch all SDK errors with a single ``except`` clause, or
catch a specific subclass when they need to react to one kind of failure.

When an SDK error is raised because of a lower-level exception, raise it
with ``from`` so the original exception is kept as ``__cause__``::

    try:
        response = client.send(request)
    except OSError as exc:
        raise ProviderError("Provider request failed") from exc
"""


class ShapeIn3DError(Exception):
    """Base class for all errors raised by the ShapeIn3D SDK."""


class ConfigurationError(ShapeIn3DError):
    """The SDK configuration is missing a value or contains an invalid one."""


class ValidationError(ShapeIn3DError):
    """Input or data passed to the SDK is invalid."""


class ProviderError(ShapeIn3DError):
    """An external provider, such as an AI model service, failed."""


class GeometryError(ShapeIn3DError):
    """Creating, modifying or measuring geometry failed."""


class ExportError(ShapeIn3DError):
    """Writing a model to an output format failed."""
