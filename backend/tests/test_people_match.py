from app.services.call_agent import CallStore


class Mem:
    def __init__(self): self.d = {}
    def get(self, k): return self.d.get(k)
    def put(self, k, v): self.d[k] = v
    def items(self, prefix, suffix=""): return [(k, v) for k, v in self.d.items() if k.startswith(prefix) and k.endswith(suffix)]
    def keys(self, prefix): return [k for k in self.d if k.startswith(prefix)]
    def delete(self, k): return self.d.pop(k, None) is not None


def store_with(people):
    st = CallStore(Mem(), "secret")
    for i, (name, phone) in enumerate(people):
        st.save({"id": f"{i:016x}", "user": "u", "status": "done", "started_at": f"2026-12-0{i + 1}T10:00:00", "contact_name": name, "phone": phone, "rows": [], "title": "t", "summary": "s"})
    return st


def test_first_name_and_spelling_differences_find_the_one_person():
    st = store_with([("Ravi Kumar", "+91 98765 43210"), ("Priya", "")])
    assert st.resolve_person("u", "Ravi")["phone"] == "+91 98765 43210"        # only the first name
    assert st.resolve_person("u", "ravi kumar 😀")["name"] == "Ravi Kumar"     # emoji and capitals
    assert st.resolve_person("u", "Priyaa")["name"] == "Priya"                 # a spelling slip
    assert st.resolve_person("u", "Sunil") is None                             # somebody new
    assert st.phone_for("u", "Ravi") == "+91 98765 43210"


def test_two_people_who_both_fit_are_never_merged():
    st = store_with([("Ravi Kumar", "+91 98765 43210"), ("Ravi Shankar", "+91 91234 56789")])
    assert st.resolve_person("u", "Ravi") is None
    assert st.resolve_person("u", "Ravi Shankar")["phone"] == "+91 91234 56789"


def test_unnamed_message_gets_suggestions_with_the_person_named_in_it_first():
    st = store_with([("Ravi Kumar", "+91 98765 43210"), ("Priya", ""), ("Sam Carter", "+1 202 555 0101")])
    call = {"dialogue": [{"speaker": "me", "text": "Hi Priya, the quote is ready"}]}
    sug = st.suggest_for("u", call)
    assert sug[0]["name"] == "Priya" and {s["name"] for s in sug} == {"Ravi Kumar", "Priya", "Sam Carter"}
