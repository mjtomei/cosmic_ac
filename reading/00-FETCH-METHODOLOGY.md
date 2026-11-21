# Fetch methodology — canonical rules for acquisition sweeps

Distilled from every sweep since 2026-07; workflow prompts should reference or
inline this file rather than re-deriving technique. Updated when a new failure
mode or technique is proven.

## The order of operations (per target)

1. **Resolve identity FIRST.** Full citation + DOI before any fetch attempt.
   No identity → run reverse resolution: Crossref filter query from whatever
   is known (journal ISSN + volume + page; title fragment + year; author +
   venue). Publisher URLs usually encode identity — OUP embeds
   `vol/issue/page`, JSTOR stables are `10.2307/<stable>`, Springer/Wiley
   embed the DOI. **A miss recorded without a DOI is not a result; it is an
   unresolved lead and must be flagged as such.** (Root cause of the
   Alonso-Matouschek escape: URL-only MISS shelved in July; the LSE green
   copy sat in OpenAlex the whole time.)
2. **OA indexes before fetching anything:** Unpaywall v2 (by DOI) and OpenAlex
   `locations[]` (landing + pdf urls, repository copies). These are unmetered
   or nearly so. Semantic Scholar as third opinion.
3. **Distinguish CHECKED-AND-ABSENT from CHECK-FAILED.** A 429/quota-out is
   not a negative. Record `oa_status: unknown (rate-limited)` and retry later
   — never let an infrastructure failure become "no OA copy exists." Verify
   claimed-free hints too (a Beheim oa_hint asserted the Nature VoR was free;
   it was not; Unpaywall+S2 both claimed green OA for Webb 2012 at a Sussex
   figshare record that is permanently embargoed and serves no file).
4. **Author-side routes** when indexes say closed: institutional repository
   guessed from author affiliation (LSE eprints, ANU, DASH, eScholarship,
   DiVA, PURE instances), personal sites live AND via Wayback CDX (dead
   pages: Norenzayan's UBC, Johnson's squatted domain, Copp's Weebly),
   academia.edu asset-scrape (page images at attachments.academia-assets.com
   rebuild into a PDF — Ulrich, Velasquez 2003).
5. **Aggregators and mirrors:** national OJS hosts (tidsskrift.dk, RACO.cat,
   Dialnet, redalyc/scielo), Europe PMC render endpoint (beats Cloudflare on
   RoyalSoc/PNAS/Wiley VoRs), DSpace/Omeka bitstream APIs, `lawcat`-style
   catalogs, govinfo for anything a committee ever printed (public domain),
   IA serials microfilm (`sim_<journal>_<year>` — but PAR stops at 1961;
   check coverage before promising).
6. **Anthology/reprint route** for pre-1990 classics: Google Books
   SearchWithinVolume on a distinctive phrase locates which readers carry the
   piece; IA loans API (`is_lendable`, not just item existence) gives real
   borrowability. Negative control the scan first — a zero-hit phrase search
   on one Google volume means an index gap, not absence (that step caught the
   Price "rather more than" misquote).
7. **Browser-hardness ladder:** curl w/ UA → headless Chromium → **headless
   Firefox (clears Cloudflare where Chromium fails: HathiTrust, T&F, Wiley)**
   → warmed sessions → Wayback Save-Page-Now (archive.org's egress beats
   IP-scoped WAF blocks) → EBSCO-style response sniffing with service workers
   blocked (viewer Download buttons often never fire download events).
   **Never automate past a CAPTCHA** — that is the stop line; route to
   Matthew's browser with exact URLs and VERIFIED IDs.
8. **Never construct IDs from patterns.** The one bad JPASS download came
   from a pattern-guessed JSTOR stable ID. Resolve IDs from Crossref/OpenAlex
   or the target site's own search; when handing a human a download list,
   every ID must be verified, and say "confirm title on screen before
   downloading."

## Version doctrine

**Any legitimate version is a success.** Working papers, accepted manuscripts,
and preprints carrying the work's substance count as FETCHED — never report
located-needs-human for a paywalled VoR while an earlier version is obtainable
(the Gross & Fosse WP, the NBER copies of AER/QJE papers, and the LSE
Alonso-Matouschek postprint are all working copies of record here). Prefer the
VoR when both are reachable; when only an earlier version lands, record exactly
what it is and the published citation, and **never cite one version's
pagination or wording as another's** (the Hsieh-Moretti 8.9%-vs-3.7% and the
Beheim "determines/determined" title drift are the standing cautionary
examples). The original stays on the acquisition list only when it is
load-bearing per the de-risk-not-replace rule.

## Verification (unchanged, mandatory)

%PDF magic + early-page title/author match against the resolved identity;
record the VERSION (VoR / accepted / preprint / WP) and never cite one
version's pagination as another's; page-1 provenance stamps on rendered HTML;
filenames tell the truth (rename stand-ins for what they actually are).

## Ledger hygiene

Every target ends in exactly one state: FETCHED (with version), LOCATED-NEEDS-
HUMAN (with the specific action and verified ID), CHECKED-AND-ABSENT (with
which indexes said so), or UNRESOLVED-IDENTITY / CHECK-FAILED (retry queue —
never silently dropped). Re-hunts read the prior ledger and skip exhausted
angles by name.

## Index budgets, and the cached client (added 2026-11-20)

OpenAlex is no longer unmetered. Measured 2026-11-20 from response headers:

| Call | Cost |
|---|---|
| one work by DOI or OpenAlex id (includes `referenced_works` and OA locations) | 0 credits |
| list or filter call, up to 200 results a page (`filter=cites:W…`) | 1 credit |
| keyword search (`?search=…`) | 10 credits |

Without a key the budget is 1,000 credits a day and is **shared by everyone on
the same IP address** — every Claude session on this machine and every agent
they spawn. A free key (openalex.org/settings/api) has its own 10,000 a day.
The 2026-11-20 search ran dry because eight agents each used keyword search
to find works, as the old workflow templates told them to.

Rules that follow:

1. **Use `reading/tools/citegraph.py`, not raw calls.** It caches every
   response in `~/reading/.citegraph-cache/` (shared by all sessions), resolves
   identity through Crossref (free), reads references from the free
   single-work call, pulls citers 200 a page most-cited first, and falls back
   to Semantic Scholar and then OpenCitations when the budget is gone. Seventeen
   seeds — references and the top 200 citers each, 3,723 distinct works — cost
   46 credits.
2. **Never call OpenAlex keyword search from an agent.** One hundred such calls
   are the whole day.
3. **Walk once, by script, before any fan-out.** The graph walk is
   deterministic; do it in one process and hand agents the candidate table.
   Agents spend their effort reading and judging, which is what they are for.
4. **Confirm identity by author and year, not title words.** A title-keyword
   match took Gopalan et al. 2023 for Hébert-Johnson et al. 2018, and returned
   working-paper or reprint records for Acemoglu & Wolitzky and McGuire &
   Olson. Crossref has no record for many books, arXiv-only papers and PMLR
   proceedings; those are CHECK-FAILED, not absent.
5. **Open-access status is free.** `citegraph.py oa <doi> …` reads it from the
   single-work call. Unpaywall wants a contact e-mail in every request; do not
   send one without Matthew's say-so.
6. **A free key is installed on this machine since 2026-11-20** (Matthew
   requested it with `reading/tools/openalex_key.py` and activated it): the
   client reads it from `~/.config/citegraph/openalex_api_key` and the budget
   is 10,000 credits a day for this machine alone. The key is never printed,
   cached or committed. `citegraph.py budget` shows whether it is in use.
7. **Sites that show a bot check are Matthew's to open.** Do not use a
   headless browser, an archive copy or any other route to get from elsewhere
   what a live site refused. List the link for him, or look for the work on a
   different legitimate host. On 2026-11-20 six such papers reached the shelf
   by his own browser on the Mac and a copy over ssh (the `macbook-pro`
   machine on the private network; key-based, no password).

## Sibling: transcription

Turning an acquired scan into a readable, citable markdown edition has its
own canonical doc: `00-TRANSCRIPTION-METHODOLOGY.md` (script extraction →
in-place LLM smoothing → optional translation glosses → invariants +
ledgers). Workflow scripts in `.claude/workflows/transcription/`.
