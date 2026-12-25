"""Официальный Threads API: публикация своих постов, ответы и показатели. Документация: developers.facebook.com/documentation/threads
Токен вводит владелец на сервере (THREADS_TOKEN, THREADS_USER_ID), в репозитории и в чатах его нет."""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("THREADS_BASE", "https://graph.threads.com/v1.0")
WAIT = float(os.environ.get("THREADS_WAIT", "30"))  # Meta советует ждать около 30 секунд между созданием и публикацией
METRICS = ("views", "likes", "replies", "reposts", "quotes", "shares")


class ThreadsError(Exception):
    pass


class Threads:
    def __init__(self, token, user_id):
        self.token, self.user = token, user_id

    def call(self, method, path, **params):
        params["access_token"] = self.token
        data = urllib.parse.urlencode(params)
        url = f"{BASE}/{path}" + ("" if method == "POST" else "?" + data)
        req = urllib.request.Request(url, data=data.encode() if method == "POST" else None, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read())["error"]["message"]
            except Exception:
                msg = f"HTTP {e.code}"
            raise ThreadsError(msg.replace(self.token, "***")) from None
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            raise ThreadsError(f"нет связи: {type(e).__name__}") from None

    def refresh(self):
        """Долгий ключ живёт 60 дней. Возвращает новый ключ и срок в секундах."""
        q = urllib.parse.urlencode(dict(grant_type="th_refresh_token", access_token=self.token))
        try:
            with urllib.request.urlopen(f"{BASE.removesuffix('/v1.0')}/refresh_access_token?{q}", timeout=30) as r:
                d = json.loads(r.read())
            return d["access_token"], int(d.get("expires_in", 0))
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as e:
            raise ThreadsError(f"ключ не продлён: {type(e).__name__}") from None

    def publish(self, text, image=""):
        if len(text) > 500:
            raise ThreadsError(f"в посте {len(text)} знаков, можно 500")
        p = dict(media_type="IMAGE", image_url=image, text=text) if image else dict(media_type="TEXT", text=text)
        box = self.call("POST", f"{self.user}/threads", **p)["id"]
        time.sleep(WAIT)
        return self.call("POST", f"{self.user}/threads_publish", creation_id=box)["id"]

    def replies(self, media_id):
        out, params = [], dict(fields="id,text,username,timestamp", limit=100)
        while True:
            d = self.call("GET", f"{media_id}/replies", **params)
            out += d.get("data", [])
            after = d.get("paging", {}).get("cursors", {}).get("after")
            if not after or not d.get("data") or len(out) >= 2000:
                return out
            params["after"] = after

    def metrics(self, media_id):
        d = self.call("GET", f"{media_id}/insights", metric=",".join(METRICS))
        return {x["name"]: x["values"][0]["value"] for x in d.get("data", []) if x.get("values")}
