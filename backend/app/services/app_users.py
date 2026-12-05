"""Accounts for the Talkwise phone app: sign up, sign in, and a signed token the phone sends with every request.

Passwords are stored only as salted scrypt hashes.
Tokens are HMAC-signed with SESSION_SECRET (user id + expiry), so nothing is looked up or stored per login.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import threading
import time

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TOKEN_DAYS = 90


class AccountError(Exception):
    """A message that is safe to show on the phone."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message, self.status = message, status


def _hash(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32).hex()


class UserStore:
    def __init__(self, storage, secret: str) -> None:
        self._storage, self._secret = storage, secret.encode()
        self._lock = threading.Lock()
        self._cache: tuple[float, dict] | None = None  # (when, users) so a request does not wait for the database every time

    # -- storage ---------------------------------------------------------------------------------------------------
    KEY = "users.json"

    def _load(self, fresh: bool = False) -> dict[str, dict]:
        if not fresh and self._cache and time.time() - self._cache[0] < 15:
            return self._cache[1]
        try:
            data = json.loads((self._storage.get(self.KEY) or b"{}").decode("utf8"))
            data = data if isinstance(data, dict) else {}
        except ValueError:
            data = {}
        self._cache = (time.time(), data)
        return data

    def _save(self, users: dict[str, dict]) -> None:
        self._storage.put(self.KEY, json.dumps(users, ensure_ascii=False).encode("utf8"))
        self._cache = (time.time(), users)

    # -- accounts --------------------------------------------------------------------------------------------------
    def sign_up(self, name: str, email: str, password: str) -> dict:
        name, email = " ".join(name.split())[:80], email.strip().lower()
        if len(name) < 2:
            raise AccountError("Please enter your name.")
        if not EMAIL_RE.match(email) or len(email) > 120:
            raise AccountError("That email address does not look right.")
        if len(password) < 8:
            raise AccountError("Choose a password of at least 8 characters.")
        with self._lock:
            users = dict(self._load(fresh=True))  # the real list, never a few-seconds-old copy, so a duplicate sign-up is always caught
            if any(u["email"] == email for u in users.values()):
                raise AccountError("There is already an account with this email. Sign in instead.", 409)
            salt = secrets.token_bytes(16)
            uid = secrets.token_hex(8)
            users[uid] = {"id": uid, "name": name, "email": email, "salt": salt.hex(), "hash": _hash(password, salt), "created": time.time()}
            self._save(users)
        return self.public(users[uid])

    def sign_in(self, email: str, password: str) -> dict:
        email = email.strip().lower()
        with self._lock:
            users = self._load()
        user = next((u for u in users.values() if u["email"] == email), None)
        # Always do the hashing work, so a wrong email and a wrong password look the same (and take the same time).
        salt = bytes.fromhex(user["salt"]) if user else b"\0" * 16
        ok = hmac.compare_digest(_hash(password, salt), user["hash"] if user else "0" * 64)
        if not user or not ok:
            raise AccountError("Email or password is not right.", 401)
        return self.public(user)

    # -- forgotten password: a 6-digit code by e-mail, valid for 15 minutes, 5 tries ---------------------------------------
    def start_reset(self, email: str) -> tuple[dict, str] | None:
        """(the person, the code to e-mail) or None when there is no such account. The caller answers the same either way."""
        email = email.strip().lower()
        with self._lock:
            users = dict(self._load(fresh=True))
            u = next((x for x in users.values() if x["email"] == email), None)
            if u is None:
                return None
            code = f"{secrets.randbelow(1_000_000):06d}"
            salt = secrets.token_hex(8)
            users[u["id"]] = {**u, "reset": {"salt": salt, "hash": hashlib.sha256((salt + code).encode()).hexdigest(), "exp": time.time() + 900, "tries": 0}}
            self._save(users)
            return self.public(u), code

    def finish_reset(self, email: str, code: str, new_password: str) -> None:
        email = email.strip().lower()
        if len(new_password) < 8:
            raise AccountError("Choose a password of at least 8 characters.")
        with self._lock:
            users = dict(self._load(fresh=True))
            u = next((x for x in users.values() if x["email"] == email), None)
            r = (u or {}).get("reset")
            if not u or not r or r["exp"] < time.time() or r["tries"] >= 5:
                raise AccountError("That code is not valid any more. Ask for a new one.", 400)
            if not hmac.compare_digest(hashlib.sha256((r["salt"] + code.strip()).encode()).hexdigest(), r["hash"]):
                users[u["id"]] = {**u, "reset": {**r, "tries": r["tries"] + 1}}
                self._save(users)
                raise AccountError("That code is not right.", 400)
            salt = secrets.token_bytes(16)
            users[u["id"]] = {k: v for k, v in u.items() if k != "reset"} | {"salt": salt.hex(), "hash": _hash(new_password, salt)}
            self._save(users)

    # -- forgot password: a 6-digit code by e-mail, valid 15 minutes, 5 tries ----------------------------------------
    RESET_MINUTES, RESET_TRIES = 15, 5

    def start_reset(self, email: str) -> tuple[dict, str] | None:
        """(person, code) for a known e-mail, else None. The caller e-mails the code and answers the same either way."""
        email = email.strip().lower()
        with self._lock:
            users = dict(self._load(fresh=True))
            u = next((x for x in users.values() if x["email"] == email), None)
            if u is None:
                return None
            code = f"{secrets.randbelow(10**6):06d}"
            users[u["id"]] = {**u, "reset": {"hash": hashlib.sha256((code + u["salt"]).encode()).hexdigest(), "exp": time.time() + self.RESET_MINUTES * 60, "tries": 0}}
            self._save(users)
            return self.public(u), code

    def finish_reset(self, email: str, code: str, new_password: str) -> None:
        email = email.strip().lower()
        bad = AccountError("That code is not right or has expired. Ask for a new one.", 400)
        if len(new_password) < 8:
            raise AccountError("Choose a password of at least 8 characters.")
        with self._lock:
            users = dict(self._load(fresh=True))
            u = next((x for x in users.values() if x["email"] == email), None)
            r = (u or {}).get("reset")
            if not u or not r or r["exp"] < time.time() or r["tries"] >= self.RESET_TRIES:
                raise bad
            if not hmac.compare_digest(hashlib.sha256((code.strip() + u["salt"]).encode()).hexdigest(), r["hash"]):
                users[u["id"]] = {**u, "reset": {**r, "tries": r["tries"] + 1}}
                self._save(users)
                raise bad
            salt = secrets.token_bytes(16)
            users[u["id"]] = {k: v for k, v in u.items() if k != "reset"} | {"salt": salt.hex(), "hash": _hash(new_password, salt)}
            self._save(users)

    def set_country(self, user_id: str, code: str) -> dict:
        with self._lock:
            users = dict(self._load(fresh=True))
            if user_id not in users:
                raise AccountError("Account not found.", 404)
            users[user_id] = {**users[user_id], "country": code}
            self._save(users)
            return self.public(users[user_id])

    def delete_account(self, user_id: str, password: str) -> None:
        """Removes the login itself (after the password is checked). The person's calls and files are removed by the caller."""
        with self._lock:
            users = dict(self._load(fresh=True))
            u = users.get(user_id)
            if not u or not hmac.compare_digest(_hash(password, bytes.fromhex(u["salt"])), u["hash"]):
                raise AccountError("That password is not right.", 403)
            users.pop(user_id)
            self._save(users)

    def get(self, user_id: str) -> dict | None:
        u = self._load().get(user_id)
        return self.public(u) if u else None

    @staticmethod
    def public(u: dict) -> dict:
        return {"id": u["id"], "name": u["name"], "email": u["email"], "country": u.get("country", "")}

    # -- tokens ----------------------------------------------------------------------------------------------------
    def _sig(self, body: str) -> str:
        return hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()[:40]

    def issue(self, user_id: str) -> str:
        body = f"{user_id}.{int(time.time()) + TOKEN_DAYS * 86400}"
        return f"{body}.{self._sig(body)}"

    def verify(self, token: str) -> dict | None:
        try:
            uid, exp, sig = token.split(".")
            if not hmac.compare_digest(sig, self._sig(f"{uid}.{exp}")) or int(exp) < time.time():
                return None
        except ValueError:
            return None
        return self.get(uid)
