

def test_old_used_tool_lines_reach_the_model_as_plain_notes(store):
    """D-B22: saved '[used tool {json} -> result]' lines were copied by the model as fake calls."""
    from escanor.core.prompts import PromptBuilder
    session = store.create()
    session.append_user("draw")
    from escanor.models.base import ModelResponse
    session.append_assistant(ModelResponse(text='[used draw_on_screen {"shapes": [{"at": [1, 2]}]} -> Drew 4 shape(s).]\nDone!'), "gemini:x")
    sent = [m for m in PromptBuilder().build(session) if m["role"] == "assistant"][-1]["content"]
    assert "[used" not in sent and "{" not in sent
    assert sent.startswith("(Earlier I ran the draw_on_screen tool. It returned: Drew 4 shape(s).)") and "Done!" in sent
    assert "[used" in session.messages[-1]["content"]                 # the saved conversation is untouched
