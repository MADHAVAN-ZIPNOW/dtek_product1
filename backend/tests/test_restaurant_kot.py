import pytest
from app.services import restaurant as rs


class Mem:
    def __init__(self): self.d = {}
    def get(self, k): return self.d.get(k)
    def put(self, k, v): self.d[k] = v


def test_kot_prints_only_new_dishes():
    st = rs.RestaurantStore(Mem(), "secret")
    st.set_menu("u", [{"name": "Butter Naan", "price": 40, "alt": "", "category": ""}, {"name": "Paneer Tikka", "price": 220, "alt": "", "category": ""}])
    st.apply("u", {"table": 5, "add": [{"item": "Butter Naan", "qty": 2}]})
    oid = st.state("u")["open"][0]["id"]
    first = st.kot("u", oid)
    assert first["table"] == 5 and first["items"] == [{"name": "Butter Naan", "qty": 2, "note": ""}]
    with pytest.raises(rs.RestaurantError):
        st.kot("u", oid)
    st.apply("u", {"add": [{"item": "Butter Naan", "qty": 1}, {"item": "Paneer Tikka", "qty": 1}]})
    second = st.kot("u", oid)
    assert {(i["name"], i["qty"]) for i in second["items"]} == {("Butter Naan", 1), ("Paneer Tikka", 1)}
    assert second["no"] == 2
    assert len(st.kot("u", oid, again=True)["items"]) == 2
    assert any("TABLE 5" in l["t"] for l in rs.kot_lines(first))
