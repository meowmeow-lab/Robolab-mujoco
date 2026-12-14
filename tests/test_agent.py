"""Offline checks for Ark planning and MuJoCo execution."""
import io
import json

import pytest


from scripts import agent


def test_ark(monkeypatch):
    monkeypatch.setenv("ARK_API_KEY", "demo")
    monkeypatch.delenv("ARK_MODEL", raising=False)

    def reply(req, timeout):
        body = json.loads(req.data)
        assert body["model"] == "deepseek-v4-1-flash-economy-261017"
        assert body["messages"][-1]["content"] == "红放在蓝上面"
        assert req.get_header("Authorization") == "Bearer demo"
        assert timeout == 60
        content = json.dumps({"colors": ["blue", "red"]})
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": content}}]}).encode())

    monkeypatch.setattr(agent, "urlopen", reply)
    assert agent.ark("红放在蓝上面") == ("blue", "red")


def test_ark_model_override(monkeypatch):
    monkeypatch.setenv("ARK_API_KEY", "demo")
    monkeypatch.setenv("ARK_MODEL", "custom-endpoint")

    def reply(req, timeout):
        assert json.loads(req.data)["model"] == "custom-endpoint"
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": '{"colors":["red"]}'}}]}).encode())

    monkeypatch.setattr(agent, "urlopen", reply)
    assert agent.ark("红色放到目标台") == ("red",)


@pytest.mark.parametrize("plan", [
    {"colors": []}, {"colors": ["red", "red"]}, {"colors": ["pink"]},
    {"colors": ["blue"], "position": "left"}, {"error": "不支持并排"}, None,
])
def test_reject(plan):
    with pytest.raises(ValueError):
        agent.validate(plan)


def test_stack():
    assert agent.simulate(("yellow", "green", "blue", "red"), 3, False)
