"""Images in requests: tool-result images per provider, and vision requests (user messages with images)."""
from escanor.models.anthropic_provider import AnthropicModel
from escanor.models.base import ModelResponse, ToolCall
from escanor.models.images import FOLLOW_UP_TEXT, MISSING_TEXT
from escanor.models.ollama_provider import OllamaModel
from escanor.models.openai_provider import OpenAIModel
from escanor.tools.base import ToolResult

JPEG = b"\xff\xd8\xff\xe0fake-jpeg"


def _history(tmp_path, store):
    image = tmp_path / "shot.jpg"
    image.write_bytes(JPEG)
    session = store.create()
    session.append_user("what's on my screen?")
    call = ToolCall("c1", "look_at_screen", {})
    session.append_assistant(ModelResponse(tool_calls=[call]), "x:y")
    session.append_tool_result(call, ToolResult(ok=True, output="Screenshot attached.", data={"images": [str(image)]}))
    session.append_assistant(ModelResponse(text="An error dialog."), "x:y")
    return session, image


def test_session_stores_image_paths_not_bytes(tmp_path, store):
    session, image = _history(tmp_path, store)
    assert store.load(session.id).messages[2]["images"] == [str(image)]


def test_claude_gets_image_inside_tool_result(tmp_path, store):
    session, _ = _history(tmp_path, store)
    out = AnthropicModel("claude-haiku-5-5", api_key="k")._to_claude_messages(session.messages)
    content = out[2]["content"][0]["content"]
    assert content[0] == {"type": "text", "text": "Screenshot attached."}
    assert content[1]["type"] == "image" and content[1]["source"]["media_type"] == "image/jpeg"


def test_claude_notes_missing_image(tmp_path, store):
    session, image = _history(tmp_path, store)
    image.unlink()
    out = AnthropicModel("claude-haiku-5-5", api_key="k")._to_claude_messages(session.messages)
    assert out[2]["content"][0]["content"][1] == {"type": "text", "text": MISSING_TEXT}


def test_openai_gets_image_in_user_message_after_tool_results(tmp_path, store):
    session, _ = _history(tmp_path, store)
    out = OpenAIModel._to_openai_messages(session.messages)
    assert [m["role"] for m in out] == ["user", "assistant", "tool", "user", "assistant"]
    follow_up = out[3]["content"]
    assert follow_up[0]["text"] == FOLLOW_UP_TEXT and follow_up[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_openai_unchanged_without_images(store):
    session = store.create()
    session.append_user("hi")
    assert OpenAIModel._to_openai_messages(session.messages) == [{"role": "user", "content": "hi"}]


def test_ollama_gets_images_on_user_message(tmp_path, store):
    session, _ = _history(tmp_path, store)
    out = OllamaModel._to_ollama_messages(session.messages)
    assert out[3]["role"] == "user" and out[3]["images"] and out[3]["content"] == FOLLOW_UP_TEXT


def test_vision_request_carries_images_for_every_provider(tmp_path):
    image = tmp_path / "shot.jpg"
    image.write_bytes(JPEG)
    message = [{"role": "user", "content": "what is this?", "images": [str(image)]}]
    openai = OpenAIModel._to_openai_messages(message)[0]["content"]
    assert openai[0] == {"type": "text", "text": "what is this?"} and openai[1]["image_url"]["url"].startswith("data:image/jpeg")
    claude = AnthropicModel("claude-haiku-5-5", api_key="k")._to_claude_messages(message)[0]["content"]
    assert claude[0]["type"] == "image" and claude[1] == {"type": "text", "text": "what is this?"}
    ollama = OllamaModel._to_ollama_messages(message)[0]
    assert ollama["content"] == "what is this?" and len(ollama["images"]) == 1
