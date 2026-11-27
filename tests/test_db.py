from lifeos.db import Memory


def make():
    m = Memory(":memory:")
    m.ensure_user(1, "Vaibhav")
    return m


def test_mode_default_and_switch():
    m = make()
    assert m.get_mode(1) == "advisor"
    m.set_mode(1, "reply")
    assert m.get_mode(1) == "reply"


def test_history_order_and_clear():
    m = make()
    m.add_message(1, "user", "hi")
    m.add_message(1, "assistant", "hello")
    assert m.recent_messages(1) == [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
    ]
    m.clear_history(1)
    assert m.recent_messages(1) == []


def test_facts_dedupe_case_insensitive_people():
    m = make()
    assert m.add_facts(1, ["Has an exam on Friday", "has an exam on friday"], person="Priya") == 1
    assert m.add_facts(1, ["Loves chai"], person="priya") == 1
    assert m.add_facts(1, ["Texts in Hinglish"]) == 1
    p = m.get_person(1, "PRIYA")
    assert p.name == "Priya" and p.facts == ["Has an exam on Friday", "Loves chai"]
    ctx = m.memory_context(1)
    assert "Texts in Hinglish" in ctx and "About Priya" in ctx


def test_forget_person_and_everything():
    m = make()
    m.add_facts(1, ["likes cricket"], person="Rahul")
    assert m.forget_person(1, "rahul")
    assert m.get_person(1, "Rahul") is None
    assert not m.forget_person(1, "nobody")
    m.add_facts(1, ["x"])
    m.forget_everything(1)
    assert m.memory_context(1) == ""


def test_facts_capped():
    from lifeos.db import MAX_FACTS_PER_SUBJECT
    m = make()
    m.add_facts(1, [f"fact {i}" for i in range(MAX_FACTS_PER_SUBJECT + 5)])
    facts = m.user_facts(1)
    assert len(facts) == MAX_FACTS_PER_SUBJECT and facts[-1] == f"fact {MAX_FACTS_PER_SUBJECT + 4}"


def test_users_are_isolated():
    m = make()
    m.ensure_user(2, "Other")
    m.add_facts(1, ["secret"], person="Priya")
    assert m.list_people(2) == [] and m.get_person(2, "Priya") is None
