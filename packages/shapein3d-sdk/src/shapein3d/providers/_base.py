"""Base class for the provider data models. Internal to the providers package."""

from pydantic import ConfigDict

from shapein3d.contracts import ContractModel


class _ProviderModel(ContractModel):
    """A ContractModel whose validation errors do not print the rejected input.

    The models of this package hold image bytes and whatever a provider
    returned. Pydantic's error text normally repeats the rejected value, so a
    caught or logged ``ValidationError`` would carry it. With
    ``hide_input_in_errors`` the text omits the value. ``errors()`` still lists
    the input unless it is called with ``include_input=False``, so applications
    that log error details should pass that argument.
    """

    model_config = ConfigDict(hide_input_in_errors=True)
