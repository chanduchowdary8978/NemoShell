import pytest
from nemoshell.providers import LLMProvider, ProviderError


def test_empty_chat_completion_has_clear_provider_error():
    with pytest.raises(ProviderError, match="empty response"):
        LLMProvider._extract_json(None)


def test_empty_string_chat_completion_has_clear_provider_error():
    with pytest.raises(ProviderError, match="empty response"):
        LLMProvider._extract_json("   ")
