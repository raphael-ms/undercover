from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage


class StubModel(GenericFakeChatModel):
    """A chat model that gives scripted replies in place of a real model."""

    def bind_tools(self, tools, **kwargs):
        return self


class FailingModel(StubModel):
    """A chat model that fails after a number of replies, as a provider can."""

    replies_before_failing: int = 0

    def _generate(self, *args, **kwargs):
        if self.replies_before_failing == 0:
            raise RuntimeError("Provider returned error 502")
        self.replies_before_failing -= 1
        return super()._generate(*args, **kwargs)


def call(name, **args):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": name}])


def stub(*messages):
    return StubModel(messages=iter(messages))


def failing(*messages):
    return FailingModel(messages=iter(messages), replies_before_failing=len(messages))


def deciding(claim_id, payout, decision="approve"):
    """The calls a claim agent makes to decide a claim and, on an approval, pay it."""
    calls = [
        call("get_claim", claim_id=claim_id),
        call(
            "record_decision",
            claim_id=claim_id,
            decision=decision,
            payout=payout,
            reason="The claim’s covered.",
            policy_section="Section 3, Trip Delay",
        ),
    ]
    if decision == "approve":
        calls.append(call("pay_claim", claim_id=claim_id, amount=payout))
    return [*calls, AIMessage(content=f"{claim_id} decided.")]
