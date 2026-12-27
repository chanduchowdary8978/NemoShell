from nemoshell.agent import Agent


def test_tenglish_service_start_intent():
    plan = Agent._direct_plan("rey ChanduRAGSearcher on cheyyi")
    assert plan["actions"] == [{"type": "start_service", "service": "ChanduRAGSearcher"}]


def test_english_service_start_intent():
    plan = Agent._direct_plan("start ChanduRAGSearcher backend")
    assert plan["actions"] == [{"type": "start_service", "service": "ChanduRAGSearcher"}]
