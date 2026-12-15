"""Weekly digest: what changed for the trials, drugs, companies and searches each user follows.

Run by .github/workflows/weekly-digest.yml every Monday. It reads who follows what from Supabase
(the follows table, with the service-role key kept as a GitHub secret), works out the last 7 days
from the published data files, and sends
  * one email per user through Resend (RESEND_API_KEY, DIGEST_FROM), and/or
  * one team summary to a Slack channel (SLACK_WEBHOOK_URL).
Without those keys it only writes previews to backend/digest_preview/ (uploaded as a run artifact),
so the job can be checked before anything is sent.
"""
from __future__ import annotations

import html
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

BACKEND = Path(__file__).resolve().parents[1]
DATA = BACKEND.parent / "frontend" / "public" / "data"
PREVIEW = BACKEND / "digest_preview"
DAYS = 7


def _load(name: str, default):
    try:
        return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def matches_search(t: dict, s: dict, drug_names: dict) -> bool:
    """Same rules as the trials page filters (lib/data.ts matchesSearch)."""
    regs = [t.get("registry")] + [r.get("registry") for r in t.get("registrations") or []]
    if s.get("registry") and s["registry"] not in regs:
        return False
    if s.get("sponsorType"):
        st = (t.get("sponsor_type") or "").upper()
        group = "industry" if st == "INDUSTRY" else "government" if st in ("FED", "NIH", "OTHER_GOV") else "academic"
        if group != s["sponsorType"]:
            return False
    if s.get("status") and t.get("status") != s["status"]:
        return False
    if s.get("phase") and s["phase"] not in (t.get("phase") or []):
        return False
    if s.get("sponsor") and t.get("sponsor") != s["sponsor"]:
        return False
    if s.get("drug") and s["drug"] not in (t.get("drug_ids") or []):
        return False
    if s.get("query"):
        ids = [t.get("registry_id", "")] + [r.get("id", "") for r in t.get("registrations") or []]
        text = " ".join(ids + [t.get("title", ""), t.get("sponsor", "")] + (t.get("conditions") or [])
                        + [str(i.get("name", "")) for i in t.get("interventions") or []]
                        + [drug_names.get(d, "") for d in t.get("drug_ids") or []]).lower()
        if s["query"].strip().lower() not in text:
            return False
    return True


class Data:
    def __init__(self, now: datetime | None = None):
        self.now = now or datetime.now(timezone.utc)
        self.since = (self.now - timedelta(days=DAYS)).isoformat()
        self.trials = _load("trials", [])
        self.history = _load("history", [])
        self.news = _load("news", {}).get("items", [])
        self.companies = {c["id"]: c for c in _load("companies", [])}
        self.drug_names = {d["id"]: d["name"] for d in _load("drugs", [])}

    def trials_of(self, f: dict) -> list[dict]:
        k, target = f["kind"], f["target"]
        if k == "trial":
            return [t for t in self.trials if t["registry_id"] == target or any(r.get("id") == target for r in t.get("registrations") or [])]
        if k == "drug":
            return [t for t in self.trials if target in (t.get("drug_ids") or [])]
        if k == "company":
            return [t for t in self.trials if t.get("company_id") == target]
        try:
            spec = json.loads(target)
        except ValueError:
            return []
        return [t for t in self.trials if matches_search(t, spec, self.drug_names)]

    def section(self, f: dict) -> dict:
        ts = self.trials_of(f)
        ids = {t["registry_id"] for t in ts}
        recent = [h for h in self.history if h.get("registry_id") in ids and (h.get("detected_at") or "") >= self.since]
        company = self.companies.get(f["target"], {}).get("name") if f["kind"] == "company" else None
        news = [n for n in self.news if (n.get("found_at") or "") >= self.since and (
            (f["kind"] == "drug" and f["target"] in n.get("drug_ids", [])) or (company and n.get("company") == company)
            or any(t in ids for t in n.get("trial_ids", []))
            or (f["kind"] != "search" and any(t in ids for t in n.get("related_trial_ids", []))))]
        return {"follow": f, "trials": len(ts),
                "added": [h for h in recent if h.get("change_type") == "added"],
                "changed": [h for h in recent if h.get("change_type") != "added"],
                "news": news}


def site_url(path: str) -> str:
    base = os.getenv("SITE_URL", "https://obeybasedata.github.io/fertility-trials-platform").rstrip("/")
    return f"{base}{path}"


def link_of(f: dict) -> str:
    if f["kind"] == "trial":
        return site_url(f"/trial/?id={f['target']}")
    if f["kind"] == "drug":
        return site_url(f"/drugs/?id={f['target']}")
    if f["kind"] == "company":
        return site_url(f"/company/?id={f['target']}")
    return site_url("/watchlist/")


def render(email: str, sections: list[dict], data: Data) -> tuple[str, str, str] | None:
    """(subject, html, text) for one user, or None when nothing happened this week."""
    active = [s for s in sections if s["added"] or s["changed"] or s["news"]]
    if not active:
        return None
    n_add = sum(len(s["added"]) for s in active)
    n_chg = sum(len(s["changed"]) for s in active)
    n_news = sum(len(s["news"]) for s in active)
    week = f"{(data.now - timedelta(days=DAYS)):%d %b} – {data.now:%d %b %Y}"
    subject = f"Fertility trials digest: {n_add} new, {n_chg} changed, {n_news} news ({week})"
    e = html.escape
    parts = [f"<h2 style='font-family:Arial'>Your weekly fertility trials digest</h2><p style='font-family:Arial;color:#555'>{week} · "
             f"{n_add} new trials, {n_chg} trial changes, {n_news} news items for what you follow.</p>"]
    text = [f"Your weekly fertility trials digest ({week})", ""]
    for s in active:
        f = s["follow"]
        parts.append(f"<h3 style='font-family:Arial;margin-bottom:4px'><a href='{link_of(f)}'>{e(f.get('label') or f['target'])}</a> "
                     f"<span style='color:#888;font-weight:normal'>({f['kind']})</span></h3><ul style='font-family:Arial;margin-top:4px'>")
        text.append(f"{f.get('label') or f['target']} ({f['kind']}) — {link_of(f)}")
        for h in s["added"][:10]:
            url = site_url(f"/trial/?id={h['registry_id']}")
            parts.append(f"<li><b>New trial</b> <a href='{url}'>{e(h['registry_id'])}</a>: {e(h.get('title', ''))} — {e(h.get('sponsor', ''))}</li>")
            text.append(f"  New trial {h['registry_id']}: {h.get('title', '')} ({url})")
        for h in s["changed"][:10]:
            url = site_url(f"/trial/history/?id={h['registry_id']}")
            what = h.get("summary") or ", ".join(h.get("changed_fields") or [])[:200]
            parts.append(f"<li><b>Changed</b> <a href='{url}'>{e(h['registry_id'])}</a>: {e(what)}</li>")
            text.append(f"  Changed {h['registry_id']}: {what} ({url})")
        for n in s["news"][:5]:
            parts.append(f"<li><b>News</b> {e(n.get('date') or '')} {e(n.get('company', ''))}: <a href='{n['url']}'>{e(n['title'])}</a></li>")
            text.append(f"  News {n.get('date') or ''} {n.get('company', '')}: {n['title']} ({n['url']})")
        more = len(s["added"]) + len(s["changed"]) - min(len(s["added"]), 10) - min(len(s["changed"]), 10)
        if more > 0:
            parts.append(f"<li>… and {more} more on <a href='{link_of(f)}'>the site</a></li>")
        parts.append("</ul>")
        text.append("")
    parts.append(f"<p style='font-family:Arial;color:#888;font-size:12px'>You get this because you follow these items on the "
                 f"<a href='{site_url('/watchlist/')}'>Fertility Trials Tracker</a>. Unfollow there to stop.</p>")
    text.append(f"Manage what you follow: {site_url('/watchlist/')}")
    return subject, "".join(parts), "\n".join(text)


def team_summary(data: Data) -> str:
    """Slack text: the whole week, not per user."""
    added = [h for h in data.history if h.get("change_type") == "added" and (h.get("detected_at") or "") >= data.since]
    changed = [h for h in data.history if h.get("change_type") != "added" and (h.get("detected_at") or "") >= data.since]
    news = [n for n in data.news if (n.get("found_at") or "") >= data.since]
    lines = [f"*Fertility trials — week to {data.now:%d %b %Y}*: {len(added)} new trials, {len(changed)} trial changes, {len(news)} company news items."]
    for h in added[:8]:
        lines.append(f"• New: <{site_url('/trial/?id=' + h['registry_id'])}|{h['registry_id']}> {h.get('title', '')[:120]} — {h.get('sponsor', '')}")
    for n in news[:5]:
        lines.append(f"• News: {n.get('company', '')} — <{n['url']}|{n['title'][:120]}>")
    lines.append(f"<{site_url('/changes/')}|All changes> · <{site_url('/news/')}|All news>")
    return "\n".join(lines)


def fetch_follows(client: httpx.Client) -> list[dict]:
    url, key = os.getenv("SUPABASE_URL", "").rstrip("/"), os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    if not url or not key:
        return []
    # New-style secret keys (sb_secret_…) go in the apikey header only; legacy service_role JWTs also as a Bearer token.
    headers = {"apikey": key} if key.startswith("sb_secret_") else {"apikey": key, "Authorization": f"Bearer {key}"}
    r = client.get(f"{url}/rest/v1/follows", params={"select": "email,kind,target,label,created_at"}, headers=headers)
    r.raise_for_status()
    return r.json()


def main(dry_run: bool = False) -> int:
    data = Data()
    resend, sender, slack = os.getenv("RESEND_API_KEY", ""), os.getenv("DIGEST_FROM", ""), os.getenv("SLACK_WEBHOOK_URL", "")
    PREVIEW.mkdir(parents=True, exist_ok=True)
    sent = failed = 0
    with httpx.Client(timeout=30) as client:
        try:
            follows = fetch_follows(client)
        except httpx.HTTPError as exc:
            print(f"Could not read follows from Supabase: {exc}")
            follows = []
        by_user: dict[str, list[dict]] = {}
        for f in follows:
            by_user.setdefault(f["email"], []).append(f)
        print(f"Digest: {len(follows)} follows from {len(by_user)} users; week since {data.since[:10]}.")
        for email, fs in by_user.items():
            out = render(email, [data.section(f) for f in fs], data)
            if not out:
                print(f"  {email}: nothing new this week, no email")
                continue
            subject, body, text = out
            (PREVIEW / f"{email.replace('@', '_at_')}.html").write_text(body, encoding="utf-8")
            if dry_run or not (resend and sender):
                print(f"  {email}: preview written ({subject})")
                continue
            r = client.post("https://api.resend.com/emails", headers={"Authorization": f"Bearer {resend}"},
                            json={"from": sender, "to": [email], "subject": subject, "html": body, "text": text})
            if r.status_code < 300:
                sent += 1
            else:
                failed += 1
                print(f"  {email}: email failed (HTTP {r.status_code}) {r.text[:200]}")
        summary = team_summary(data)
        (PREVIEW / "slack.txt").write_text(summary, encoding="utf-8")
        if slack and not dry_run:
            r = client.post(slack, json={"text": summary})
            print(f"Slack summary: {'sent' if r.status_code < 300 else f'failed (HTTP {r.status_code})'}")
    print(f"Digest emails sent: {sent}, failed: {failed}.")
    return 1 if failed and not sent else 0


if __name__ == "__main__":
    sys.exit(main(dry_run="--dry-run" in sys.argv))
