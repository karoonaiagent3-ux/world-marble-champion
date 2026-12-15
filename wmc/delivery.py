"""Delivery: email preview proxy, approval fingerprint, and private upload to Google Drive.

Drive upload uses the owner's OAuth refresh token (scope drive.file) stored as
GitHub Actions secrets; files stay private in the owner's Drive.
"""
from __future__ import annotations
import hashlib, json, os, subprocess, urllib.parse, urllib.request

PREVIEW_MAX_MB = 7.0


def make_preview(ep_dir):
    src, dst = os.path.join(ep_dir, "final.mp4"), os.path.join(ep_dir, "preview_720.mp4")
    for crf in (30, 33, 36):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-vf", "scale=720:1280", "-c:v", "libx264", "-preset", "veryfast",
                        "-crf", str(crf), "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", dst], check=True)
        if os.path.getsize(dst) / 1e6 <= PREVIEW_MAX_MB:
            break
    return dst


def fingerprint(ep_dir):
    """Exactly what an approval covers: final video bytes + public copy + platforms + slot."""
    h = hashlib.sha256()
    with open(os.path.join(ep_dir, "final.mp4"), "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    meta = json.load(open(os.path.join(ep_dir, "metadata.json")))
    h.update(json.dumps([meta["youtube"], meta["facebook"]], sort_keys=True).encode())
    return h.hexdigest()[:24]


class Drive:
    def __init__(self, client_id, client_secret, refresh_token):
        body = urllib.parse.urlencode(dict(client_id=client_id, client_secret=client_secret, refresh_token=refresh_token,
                                           grant_type="refresh_token")).encode()
        tok = json.load(urllib.request.urlopen("https://oauth2.googleapis.com/token", body, timeout=30))
        self.h = {"Authorization": "Bearer " + tok["access_token"]}

    def _req(self, method, url, data=None, headers=None):
        req = urllib.request.Request(url, data=data, method=method, headers={**self.h, **(headers or {})})
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.headers, r.read()

    def folder(self, name, parent):
        q = urllib.parse.quote(f"name='{name}' and '{parent}' in parents and mimeType='application/vnd.google-apps.folder' and trashed=false")
        _, b = self._req("GET", f"https://www.googleapis.com/drive/v3/files?q={q}&fields=files(id)")
        files = json.loads(b)["files"]
        if files:
            return files[0]["id"]
        _, b = self._req("POST", "https://www.googleapis.com/drive/v3/files", json.dumps(
            dict(name=name, parents=[parent], mimeType="application/vnd.google-apps.folder")).encode(), {"Content-Type": "application/json"})
        return json.loads(b)["id"]

    def upload(self, path, parent, name=None):
        name = name or os.path.basename(path)
        meta = json.dumps(dict(name=name, parents=[parent])).encode()
        hdr, _ = self._req("POST", "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable", meta,
                           {"Content-Type": "application/json; charset=UTF-8"})
        with open(path, "rb") as f:
            _, b = self._req("PUT", hdr["Location"], f.read(), {"Content-Type": "application/octet-stream"})
        return json.loads(b)["id"]


def upload_day(day_dir, root_folder_id, creds):
    d = Drive(*creds)
    date = os.path.basename(day_dir.rstrip("/"))
    day_f = d.folder(date, root_folder_id)
    manifest = json.load(open(os.path.join(day_dir, "manifest.json")))
    for e in manifest["episodes"]:
        if e["status"] != "READY":
            continue
        ep_f = d.folder(e["dir"], day_f)
        for fn in ("final.mp4", "preview_720.mp4", "cover.jpg", "metadata.json", "results.json", "qc_report.json", "course_lock.json", "draws.json"):
            d.upload(os.path.join(day_dir, e["dir"], fn), ep_f)
    d.upload(os.path.join(day_dir, "manifest.json"), day_f)     # last: its presence means the batch is complete
