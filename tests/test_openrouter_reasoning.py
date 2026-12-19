"""El razonamiento no puede comerse todo el presupuesto de tokens."""

from unittest.mock import Mock, patch

from src.shared.adapters.ai.openrouter_adapter import OpenRouterAdapter


def test_generate_limits_reasoning_effort():
    response = Mock(status_code=200)
    response.json.return_value = {"choices": [{"message": {"content": "texto"}}]}

    with patch(
        "src.shared.adapters.ai.openrouter_adapter.requests.post",
        return_value=response,
    ) as post:
        assert OpenRouterAdapter().generate("hola", max_tokens=100) == "texto"

    assert post.call_args.kwargs["json"]["reasoning"] == {"effort": "none"}
