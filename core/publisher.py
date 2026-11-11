"""Writes data.json / images / state into the app's GitHub repo through the Contents API (token stays on the server side)."""
import base64
import json

import requests


class Conflict(Exception):
    pass


class GitHub:
    def __init__(self, repo, token, branch="main", api="https://api.github.com"):
        self.repo, self.token, self.branch, self.api = repo, token, branch, api

    def _h(self, raw=False):
        return {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json"}

    def get(self, path):
        u = f"{self.api}/repos/{self.repo}/contents/{path}"
        r = requests.get(u, params={"ref": self.branch}, headers=self._h(), timeout=30)
        if r.status_code == 404:
            return None, None
        r.raise_for_status()
        j = r.json()
        if j.get("content"):
            return base64.b64decode(j["content"]), j["sha"]
        r2 = requests.get(u, params={"ref": self.branch}, headers=self._h(raw=True), timeout=60)     # files over 1 MB
        r2.raise_for_status()
        return r2.content, j["sha"]

    def put(self, path, data, msg, sha=None):
        body = {"message": msg, "content": base64.b64encode(data).decode(), "branch": self.branch}
        if sha:
            body["sha"] = sha
        r = requests.put(f"{self.api}/repos/{self.repo}/contents/{path}", json=body, headers=self._h(), timeout=60)
        if r.status_code in (409, 422):
            raise Conflict(r.text[:200])
        r.raise_for_status()

    def read_json(self, path, default=None):
        raw, _ = self.get(path)
        return json.loads(raw) if raw else default

    def update_json(self, path, fn, msg):
        """Read-modify-write with retry, so edits made from the app in the meantime are never overwritten."""
        for _ in range(4):
            raw, sha = self.get(path)
            cur = json.loads(raw) if raw else None
            snap = json.dumps(cur, sort_keys=True, ensure_ascii=False)
            new = fn(cur)
            if new is None or json.dumps(new, sort_keys=True, ensure_ascii=False) == snap:
                return cur
            try:
                self.put(path, json.dumps(new, ensure_ascii=False, indent=1).encode(), msg, sha)
                return new
            except Conflict:
                continue
        raise RuntimeError(f"could not update {path} after retries")

    def put_bytes(self, path, data, msg):
        raw, sha = self.get(path)
        if raw != data:
            self.put(path, data, msg, sha)
