"""Tests de découpage tokenizer, chargement partagé et traces."""
from contextlib import nullcontext

from src.rag import chunking, models


def test_chunks_obey_tokenizer_limit(monkeypatch):
    class CharacterTokenizer:
        def encode(self, text, add_special_tokens=False):
            tokens = list(text)
            return ["<s>", *tokens, "</s>"] if add_special_tokens else tokens

        def decode(self, tokens, skip_special_tokens=True):
            return "".join(token for token in tokens if token not in {"<s>", "</s>"})

    class FakeModel:
        max_seq_length = 10
        tokenizer = CharacterTokenizer()

    monkeypatch.setattr(chunking, "load_embedding_model", lambda **kwargs: FakeModel())
    chunks = chunking.split_document("## Section\nabcdefghijklmnop", "demo.md", "public", size=8, overlap=2)
    assert len(chunks) > 1
    assert all(len(FakeModel.tokenizer.encode(chunk.text, add_special_tokens=True)) <= FakeModel.max_seq_length for chunk in chunks)
    assert all(chunk.section == "Section" for chunk in chunks)


def test_embedding_model_loader_reuses_instance(monkeypatch):
    calls = []

    class FakeModel:
        def __init__(self, path, local_files_only):
            calls.append(path)

    monkeypatch.setattr(models, "snapshot_download", lambda *args, **kwargs: "local-model")
    models.load_embedding_model.cache_clear()
    first = models.load_embedding_model(True, FakeModel)
    second = models.load_embedding_model(True, FakeModel)
    assert first is second and len(calls) == 1
    models.load_embedding_model.cache_clear()


def test_every_agent_request_is_traced_without_text(monkeypatch):
    import src.agent.loop as agent_loop

    recorded = []
    monkeypatch.setattr(agent_loop, "start_run", lambda name: nullcontext())
    monkeypatch.setattr(agent_loop, "log_request", lambda *args: recorded.append(args))

    class NoCallLLM:
        def chat(self, *args, **kwargs):
            raise AssertionError("un salut reste déterministe")

    result = agent_loop.run_agent({"id": 1, "role": "patient"}, "bonjour", llm=NoCallLLM())
    assert result["ok"] and len(recorded) == 1
    assert recorded[0][0] == "patient" and recorded[0][1] == len("bonjour")
    assert "bonjour" not in recorded[0]
