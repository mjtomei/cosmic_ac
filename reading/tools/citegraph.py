#!/usr/bin/env python3
"""citegraph.py - cheap, cached citation-graph lookups for the reading pipeline.

Why this exists (measured 2026-11-20): OpenAlex now meters anonymous use by a
daily credit budget that is SHARED BY EVERYONE ON THE SAME IP ADDRESS - 1,000
credits ($0.10) a day without a key, 10,000 ($1) with a free key. Costs:

    single work by DOI or id (includes its reference list)   0 credits
    list / filter call, up to 200 results a page              1 credit
    keyword search (?search=...)                             10 credits

The 2026-11-20 literature search ran out because eight agents each used
keyword search to find works, from a machine where other sessions share the
same budget. This tool does the same walks for a few credits:

  * identity by free-text citation goes to Crossref (free), never to
    OpenAlex keyword search;
  * backward references come from the single-work call (free) and are
    resolved in batches (1 credit per 50 works), or one by one for 0 credits
    with --free;
  * forward citations use 200-per-page list calls, most-cited first
    (1 credit per 200 citing works), with Semantic Scholar and then
    OpenCitations as fallbacks when the OpenAlex budget is gone;
  * every response is cached on disk and shared by all sessions, so a
    repeated lookup costs nothing.

Usage:
    citegraph.py budget
    citegraph.py id "Kocherlakota, Money is Memory, JET 1998"
    citegraph.py work  10.1006/jeth.1997.2357
    citegraph.py refs  10.1006/jeth.1997.2357 [--free]
    citegraph.py citers 10.1006/jeth.1997.2357 [--top 200]
    citegraph.py oa 10.1006/jeth.1997.2357 10.1017/S0020818300033324 ...
    add --json to any command for machine-readable output

Environment (all optional):
    OPENALEX_API_KEY   a free key from openalex.org/settings/api; gives this
                       machine its own $1/day budget. Never printed or cached.
    CITEGRAPH_CACHE    cache directory (default ~/reading/.citegraph-cache)

No contact e-mail is sent to any service. Only GET requests are made, to
api.openalex.org, api.crossref.org, api.semanticscholar.org and
api.opencitations.net. Responses are treated as data.
"""
import argparse
import hashlib
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

CACHE = os.environ.get("CITEGRAPH_CACHE", os.path.expanduser("~/reading/.citegraph-cache"))
KEY = os.environ.get("OPENALEX_API_KEY", "")
UA = "citegraph/1.0 (reading-pipeline script)"
OA = "https://api.openalex.org"
CR = "https://api.crossref.org"
S2 = "https://api.semanticscholar.org/graph/v1"
OC = "https://api.opencitations.net/index/v2"
TTL = 30 * 86400
SELECT = ("id,doi,title,publication_year,cited_by_count,type,open_access,"
          "best_oa_location,primary_location,authorships")
STATE = {"calls": 0, "cache_hits": 0, "oa_spent": 0, "oa_remaining": None, "oa_reset": None}


class Exhausted(RuntimeError):
    """The service refused for quota reasons; this is a failed check, not a negative."""


def _get(url, ttl=TTL, tries=4, pause=0.25):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest() + ".json")
    if ttl and os.path.exists(path) and time.time() - os.path.getmtime(path) < ttl:
        STATE["cache_hits"] += 1
        with open(path) as fh:
            return json.load(fh)
    real = url
    if KEY and url.startswith(OA):
        real += ("&" if "?" in url else "?") + "api_key=" + urllib.parse.quote(KEY)
    last = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(real, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=90) as resp:
                body = resp.read()
                headers = {k.lower(): v for k, v in resp.headers.items()}
            data = json.loads(body)
            STATE["calls"] += 1
            if url.startswith(OA):
                try:
                    STATE["oa_spent"] += int(float(headers.get("x-ratelimit-credits-used", "0")))
                    STATE["oa_remaining"] = int(float(headers.get("x-ratelimit-remaining", "nan")))
                    STATE["oa_reset"] = int(float(headers.get("x-ratelimit-reset", "nan")))
                except ValueError:
                    pass
            tmp = path + ".tmp%d" % os.getpid()
            with open(tmp, "w") as fh:
                json.dump(data, fh)
            os.replace(tmp, path)
            time.sleep(pause)
            return data
        except urllib.error.HTTPError as err:
            last = err
            if err.code == 404:
                return None
            if err.code in (402, 403, 429):
                retry_after = err.headers.get("Retry-After", "")
                long_wait = retry_after.isdigit() and int(retry_after) > 60
                if long_wait or attempt >= 1:
                    raise Exhausted("%s refused (HTTP %d)" % (urllib.parse.urlsplit(url).netloc, err.code))
                time.sleep(int(retry_after) if retry_after.isdigit() else 3)
                continue
            if err.code >= 500:
                time.sleep(2 ** (attempt + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as err:
            last = err
            time.sleep(2 ** attempt)
    raise RuntimeError("failed after %d tries: %s (%s)" % (tries, url, last))


def norm(identifier):
    """Return ('doi', '10.x/y') or ('oa', 'W123')."""
    s = identifier.strip()
    low = s.lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "http://dx.doi.org/", "https://dx.doi.org/", "doi:"):
        if low.startswith(prefix):
            return "doi", s[len(prefix):]
    if low.startswith("https://openalex.org/"):
        return "oa", s.rsplit("/", 1)[1]
    if len(s) > 1 and s[0] in "Ww" and s[1:].isdigit():
        return "oa", "W" + s[1:]
    return "doi", s


def brief(w):
    if not w:
        return None
    loc = w.get("best_oa_location") or {}
    prim = w.get("primary_location") or {}
    src = (prim.get("source") or {}).get("display_name")
    authors = [a.get("author", {}).get("display_name", "") for a in (w.get("authorships") or [])]
    first = authors[0] if authors else ""
    return {
        "openalex": (w.get("id") or "").rsplit("/", 1)[-1],
        "doi": (w.get("doi") or "").replace("https://doi.org/", ""),
        "title": w.get("title") or "",
        "year": w.get("publication_year"),
        "first_author": first + (" et al." if len(authors) > 1 else ""),
        "venue": src or "",
        "type": w.get("type") or "",
        "cited_by": w.get("cited_by_count"),
        "is_oa": (w.get("open_access") or {}).get("is_oa"),
        "oa_status": (w.get("open_access") or {}).get("oa_status"),
        "oa_url": loc.get("pdf_url") or loc.get("landing_page_url") or (w.get("open_access") or {}).get("oa_url") or "",
    }


def oa_work(identifier, with_refs=False):
    kind, value = norm(identifier)
    target = ("doi:" + urllib.parse.quote(value, safe="/:")) if kind == "doi" else value
    select = SELECT + (",referenced_works" if with_refs else "")
    return _get("%s/works/%s?select=%s" % (OA, target, select))


def oa_batch(work_ids, free=False):
    """Resolve OpenAlex work ids to metadata: 1 credit per 50, or 0 credits one by one."""
    out = []
    ids = [i.rsplit("/", 1)[-1] for i in work_ids]
    low = STATE["oa_remaining"] is not None and STATE["oa_remaining"] < 20
    if free or low:
        for wid in ids:
            w = _get("%s/works/%s?select=%s" % (OA, wid, SELECT), pause=0.12)
            if w:
                out.append(w)
        return out
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        url = "%s/works?filter=openalex:%s&per-page=200&select=%s" % (OA, "|".join(chunk), SELECT)
        try:
            data = _get(url)
        except Exhausted:
            return out + oa_batch(ids[i:], free=True)
        out.extend((data or {}).get("results", []))
    return out


def cmd_budget(args):
    w = _get("%s/works/W1989442752?select=id" % OA, ttl=0)
    return {"openalex_credits_remaining": STATE["oa_remaining"],
            "seconds_until_reset": STATE["oa_reset"],
            "using_api_key": bool(KEY),
            "probe_ok": bool(w)}


def cmd_id(args):
    q = urllib.parse.quote(args.text)
    data = _get("%s/works?query.bibliographic=%s&rows=%d&select=DOI,title,author,issued,container-title,type"
                % (CR, q, args.rows))
    rows = []
    for it in ((data or {}).get("message", {}).get("items", [])):
        authors = it.get("author") or []
        year = ((it.get("issued") or {}).get("date-parts") or [[None]])[0][0]
        rows.append({"doi": it.get("DOI", ""), "title": (it.get("title") or [""])[0], "year": year,
                     "first_author": (authors[0].get("family", "") if authors else ""),
                     "venue": (it.get("container-title") or [""])[0], "type": it.get("type", "")})
    return rows


def cmd_work(args):
    return [brief(oa_work(args.identifier))]


def cmd_refs(args):
    w = oa_work(args.identifier, with_refs=True)
    if not w:
        return []
    refs = [brief(x) for x in oa_batch(w.get("referenced_works") or [], free=args.free)]
    return sorted([r for r in refs if r], key=lambda r: -(r["cited_by"] or 0))


def cmd_citers(args):
    w = oa_work(args.identifier)
    kind, value = norm(args.identifier)
    rows, source = [], "openalex"
    try:
        if not w:
            raise Exhausted("work not in OpenAlex")
        wid = w["id"].rsplit("/", 1)[-1]
        for page in range(1, math.ceil(args.top / 200) + 1):
            data = _get("%s/works?filter=cites:%s&sort=cited_by_count:desc&per-page=200&page=%d&select=%s"
                        % (OA, wid, page, SELECT))
            got = (data or {}).get("results", [])
            rows.extend(brief(x) for x in got)
            if len(got) < 200:
                break
    except Exhausted:
        doi = value if kind == "doi" else (w or {}).get("doi", "").replace("https://doi.org/", "")
        if not doi:
            raise
        try:
            source = "semantic-scholar"
            data = _get("%s/paper/DOI:%s/citations?fields=title,year,citationCount,externalIds,venue&limit=1000"
                        % (S2, urllib.parse.quote(doi, safe="/")))
            for it in (data or {}).get("data", []):
                p = it.get("citingPaper") or {}
                rows.append({"openalex": "", "doi": (p.get("externalIds") or {}).get("DOI", ""),
                             "title": p.get("title") or "", "year": p.get("year"), "first_author": "",
                             "venue": p.get("venue") or "", "type": "", "cited_by": p.get("citationCount"),
                             "is_oa": None, "oa_status": None, "oa_url": ""})
            rows.sort(key=lambda r: -(r["cited_by"] or 0))
        except (Exhausted, RuntimeError):
            source = "opencitations (identifiers only)"
            data = _get("%s/citations/doi:%s" % (OC, urllib.parse.quote(doi, safe="/")), pause=1.0) or []
            for it in data:
                ids = dict(p.split(":", 1) for p in it.get("citing", "").split() if ":" in p)
                rows.append({"openalex": ids.get("openalex", ""), "doi": ids.get("doi", ""), "title": "",
                             "year": it.get("creation", "")[:4], "first_author": "", "venue": "", "type": "",
                             "cited_by": None, "is_oa": None, "oa_status": None, "oa_url": ""})
    for r in rows:
        r["via"] = source
    return rows[:args.top]


def cmd_oa(args):
    out = []
    for ident in args.identifiers:
        b = brief(oa_work(ident))
        out.append(b or {"doi": ident, "title": "NOT FOUND IN OPENALEX", "openalex": "", "year": None,
                         "first_author": "", "venue": "", "type": "", "cited_by": None, "is_oa": None,
                         "oa_status": "unknown", "oa_url": ""})
    return out


def show(rows, as_json):
    if as_json:
        json.dump(rows, sys.stdout, indent=1, ensure_ascii=False)
        print()
        return
    if isinstance(rows, dict):
        for k, v in rows.items():
            print("%s: %s" % (k, v))
        return
    for r in rows:
        if not r:
            continue
        cited = "" if r.get("cited_by") is None else "cited %s" % r["cited_by"]
        oa = "" if r.get("is_oa") is None else ("OA:%s %s" % (r.get("oa_status"), r.get("oa_url", "")) if r["is_oa"] else "closed")
        head = "%s (%s) %s" % (r.get("first_author", ""), r.get("year", ""), r.get("title", ""))
        print(" | ".join(x for x in [head.strip(), r.get("venue", ""), "doi:" + r["doi"] if r.get("doi") else "",
                                      cited, oa, r.get("via", "")] if x))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--json", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("budget")
    p = sub.add_parser("id"); p.add_argument("text"); p.add_argument("--rows", type=int, default=5)
    p = sub.add_parser("work"); p.add_argument("identifier")
    p = sub.add_parser("refs"); p.add_argument("identifier"); p.add_argument("--free", action="store_true")
    p = sub.add_parser("citers"); p.add_argument("identifier"); p.add_argument("--top", type=int, default=200)
    p = sub.add_parser("oa"); p.add_argument("identifiers", nargs="+")
    args = ap.parse_args()
    try:
        rows = {"budget": cmd_budget, "id": cmd_id, "work": cmd_work, "refs": cmd_refs,
                "citers": cmd_citers, "oa": cmd_oa}[args.cmd](args)
    except Exhausted as err:
        print("CHECK-FAILED (quota, not a negative): %s" % err, file=sys.stderr)
        sys.exit(3)
    try:
        show(rows, args.json)
        sys.stdout.flush()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    rem = STATE["oa_remaining"]
    print("[citegraph] network calls %d, cache hits %d, OpenAlex credits spent %d%s"
          % (STATE["calls"], STATE["cache_hits"], STATE["oa_spent"],
             "" if rem is None else ", remaining today %d" % rem), file=sys.stderr)


if __name__ == "__main__":
    main()
