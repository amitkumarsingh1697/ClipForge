"""P-5: posts, quote cards and other ideas, made from what is said in a clip."""
import subprocess

import httpx
import pytest
from pg import database, db  # noqa: F401
from test_clip_editor import clip, heard  # noqa: F401
from test_content import boss, brand, project, uploaded, work  # noqa: F401
from test_workspaces import agency, client, hire, person  # noqa: F401
from web import api, browser, code, outbox, s3_server, sql, storage  # noqa: F401

from app.modules.ai_gateway import service as ai
from app.services import cards, llm, writing
from app.utils.media import probe

SAID = "well this is the moment that nobody saw coming not even him"


@pytest.fixture
def writer(boss, monkeypatch):
    """A workspace with an AI provider. It answers with what is put into the list, and the questions are remembered."""
    monkeypatch.setattr(ai.llm, "list_models", lambda *a, **k: ["claude-sonnet-5-6"])
    boss.ok("PUT", "/ai/providers/claude/key", key="sk-secret-1234")
    boss.ok("PUT", "/ai/choice", provider="claude", model="claude-sonnet-5-6")
    answers, asked = [], []

    def chat(system, user, cfg=None, client=None, *, check=None, **kw):
        asked.append((system, user, kw))
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if check:
            check(answer)
        return answer
    monkeypatch.setattr(llm, "chat_json", chat)
    answers_asked = type("Writer", (), {"answers": answers, "asked": asked})
    return answers_asked


def write(kind, answer, monkeypatch, said=SAID, **kw):
    def chat(system, user, cfg, client, purpose, check):
        write.user, write.purpose = user, purpose
        check(answer)
        return answer
    monkeypatch.setattr(llm, "chat_json", chat)
    return writing.write(kind, said, "Video", "Clip", kw.pop("cfg", {}), **kw)


def size(picture):
    info = probe(picture)
    return info.width, info.height


def test_only_real_quotes(monkeypatch):
    assert writing.is_quote("This is the moment", SAID) and not writing.is_quote("this was the moment", SAID)
    assert not writing.is_quote("the moment nobody saw", SAID) and not writing.is_quote("…", SAID)
    assert write("quote_card", {"text": "“This is the moment.”"}, monkeypatch)["body"] == "This is the moment."
    with pytest.raises(ValueError, match="not what was said"):
        write("quote_card", {"text": "He was surprised"}, monkeypatch)
    with pytest.raises(ValueError, match="too long"):
        write("quote_card", {"text": "so " * 100}, monkeypatch, said="so " * 100)


def test_what_the_writer_returns(monkeypatch):
    out = write("x", {"title": "T", "posts": ["One", "Two"]}, monkeypatch, cfg={"brand_notes": "Calm"}, avoid=["Old one"])
    assert out == {"title": "T", "body": "One\n---\nTwo", "data": {}}
    assert "Calm" in write.user and "Old one" in write.user and SAID in write.user and write.purpose == "text_posts"
    ideas = write("ideas", {"hooks": ["A", "A", 3, " B  b "], "titles": ["T"], "descriptions": ["D"]}, monkeypatch)
    assert ideas["data"] == {"hooks": ["A", "B b"], "titles": ["T"], "descriptions": ["D"]} and write.purpose == "ideas"
    for kind, bad in [("x", {"posts": ["x" * 281]}), ("x", {"posts": "One"}), ("linkedin", {"text": " "}), ("ideas", {"hooks": ["A"]})]:
        with pytest.raises(ValueError):
            write(kind, bad, monkeypatch)


@pytest.mark.parametrize("quote", ["Short.", "word " * 44, "यह वह पल है जिसे किसी ने नहीं देखा", "x" * 220, "It's 100% {\\b1} ok, C:\\x\nnext"])
def test_a_quote_becomes_a_picture(tmp_path, quote):
    card = cards.quote_card(tmp_path / "c.jpg", quote, "Asha: CEO, 'Acme'")
    assert size(card) == (1080, 1350)
    grey = subprocess.run(["ffmpeg", "-v", "error", "-i", str(card), "-pix_fmt", "gray", "-f", "rawvideo", "-"],
                          check=True, capture_output=True).stdout
    assert max(grey) - min(grey) > 100  # there is something on it


def test_a_post_from_clip_to_file(boss, clip, writer):
    path = f"/clips/{clip['id']}/texts"
    writer.answers.append({"title": "A moment", "text": "Nobody saw it coming."})
    made = boss.ok("POST", path, kind="linkedin")
    assert (made["status"], made["body"], made["version"]) == ("writing", "", 1)
    for change in [("PUT", f"/texts/{made['id']}", {"body": "x"}), ("POST", f"/texts/{made['id']}/rewrite", {}),
                   ("PUT", f"/texts/{made['id']}/approval", {"approved": True})]:
        assert code(boss(change[0], change[1], base_version=1, **change[2])) == (409, "wrong_state")
    assert boss("GET", f"/texts/{made['id']}/file").status_code == 404
    assert work() == 1
    now, = boss.get(path)["items"]
    assert (now["status"], now["title"], now["body"], now["notes"], now["picture_url"]) == (
        "ready", "A moment", "Nobody saw it coming.", [], None)
    assert "This is the moment." in writer.asked[-1][1]  # it was written from the clip's own words
    # Approved, and a change takes that back
    text = f"/texts/{made['id']}"
    assert boss.ok("PUT", f"{text}/approval", base_version=1, approved=True)["approved_by"]
    changed = boss.ok("PUT", text, base_version=1, title="Ein Moment", body="# Größe")
    assert changed["version"] == 2 and changed["approved_by"] is None
    assert code(boss("PUT", text, base_version=1, body="Late")) == (409, "version_changed")
    file = boss("GET", f"{text}/file")
    assert file.text == "# Ein Moment\n\n# Größe\n" and "attachment" in file.headers["content-disposition"]
    # Another one: the AI knows the one before
    writer.answers.append(llm.LLMError("The provider is busy."))
    boss.ok("POST", f"{text}/rewrite", base_version=2)
    work()
    now, = boss.get(path)["items"]
    assert now["status"] == "failed" and now["error"] and now["body"] == "# Größe" and "# Größe" in writer.asked[-1][1]
    assert code(boss("PUT", f"{text}/approval", base_version=3, approved=True)) == (409, "wrong_state")
    assert boss.ok("PUT", text, base_version=3, title=now["title"], body=now["body"])["status"] == "ready"  # kept as it was
    assert boss("DELETE", text).status_code == 204 and boss.get(path)["items"] == []


def test_a_quote_card_by_hand(boss, clip, storage, tmp_path):
    path = f"/clips/{clip['id']}/texts"
    assert code(boss("POST", path, kind="linkedin")) == (409, "no_ai")
    assert code(boss("POST", path, kind="quote_card", body="x" * 221)) == (422, "invalid")
    made = boss.ok("POST", path, kind="quote_card", title="Asha", body="This is the moment.")
    assert made["status"] == "writing" and work() == 1
    now, = boss.get(path)["items"]
    assert (now["status"], now["title"], now["body"]) == ("ready", "Asha", "This is the moment.")
    first = httpx.get(now["picture_url"]).content
    (tmp_path / "card.jpg").write_bytes(first)
    assert size(tmp_path / "card.jpg") == (1080, 1350)
    boss.ok("PUT", f"/texts/{now['id']}", base_version=1, title="Asha", body="Nobody saw it coming.")
    work()
    now, = boss.get(path)["items"]
    assert now["status"] == "ready" and httpx.get(now["picture_url"]).content != first
    assert "attachment" in httpx.get(now["download_url"]).headers["content-disposition"]


def test_ideas_replace_each_other(boss, clip, writer):
    path = f"/clips/{clip['id']}/texts"
    for hook in ("First", "Second"):
        writer.answers.append({"hooks": [hook], "titles": ["T"], "descriptions": ["D"]})
        boss.ok("POST", path, kind="ideas")
        work()
    now, = boss.get(path)["items"]
    assert now["ideas"] == {"hooks": ["Second"], "titles": ["T"], "descriptions": ["D"]}
    assert code(boss("PUT", f"/texts/{now['id']}", base_version=1, body="x")) == (409, "wrong_state")


def test_nothing_is_said(boss, clip, writer, db):
    sql(db, "UPDATE clips SET engine_meta = engine_meta - 'words' WHERE id = :id", id=clip["id"])
    boss.ok("POST", f"/clips/{clip['id']}/texts", kind="linkedin")
    work()
    now, = boss.get(f"/clips/{clip['id']}/texts")["items"]
    assert now["status"] == "failed" and "Hardly anything is said" in now["error"] and writer.asked == []


def test_notes(boss, clip):
    path = f"/clips/{clip['id']}/texts"
    long = boss.ok("POST", path, kind="x", body="Fine\n---\n" + "x" * 281)
    assert long["notes"] == ["Post 2 has 281 characters. X takes 280."] and long["status"] == "ready"
    assert "3001" in boss.ok("POST", path, kind="linkedin", body="x" * 3001)["notes"][0]


def test_who_may(boss, clip, hire, agency):
    path = f"/clips/{clip['id']}/texts"
    made = boss.ok("POST", path, kind="linkedin", body="Hello")
    editor = hire(boss, "Ed", "editor", [clip["client_id"]])
    outside = hire(boss, "Out", "editor", [client(boss, "Other")])
    assert editor.get(path)["items"][0]["body"] == "Hello"
    assert editor.ok("PUT", f"/texts/{made['id']}", base_version=1, body="Hi")["version"] == 2
    stranger = agency("Another")
    for who in (outside, stranger):
        assert who("GET", path).status_code == 404 and who("POST", path, kind="x", body="a").status_code == 404
        assert who("GET", f"/texts/{made['id']}/file").status_code == 404
        assert who("DELETE", f"/texts/{made['id']}").status_code in (403, 404)
        assert who("PUT", f"/texts/{made['id']}", base_version=2, body="a").status_code == 404
    assert boss.get(path)["items"][0]["body"] == "Hi"
