import time

from app.services.stats import AppStats


class Mem:
    def __init__(self): self.d = {}
    def get(self, k): return self.d.get(k)
    def put(self, k, v): self.d[k] = v


def test_counts_downloads_updates_users_and_activity():
    st = AppStats(Mem())
    st.download("1.0.38", update=False)
    st.download("1.0.38", update=False)
    st.download("1.0.38", update=True)
    st.seen("a")
    now = time.time()
    users = {"a": {"id": "a", "name": "Ravi Kumar", "created": now - 60, "country": "GB"}, "b": {"id": "b", "name": "Sam", "created": now - 20 * 86400}}
    s = st.snapshot(users, 7)
    assert s["downloads"]["total"] == 2 and s["downloads"]["today"] == 2 and s["downloads"]["updates"] == 1 and s["downloads"]["versions"] == {"1.0.38": 2}
    assert s["users"]["total"] == 2 and s["users"]["today"] == 1 and s["users"]["last7"] == 1 and s["users"]["last30"] == 2
    assert s["users"]["active_today"] == 1 and s["calls"]["total"] == 7
    assert s["countries"] == {"GB": 1, "not chosen": 1} and s["recent"][0]["name"] == "Ravi"
    assert len(s["series"]) == 14 and "@" not in str(s["recent"])
    assert AppStats(st._storage).snapshot(users, 0)["downloads"]["total"] == 2  # it was saved
