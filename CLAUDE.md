# Tarrant County Motivated Seller Lead Scraper

## Project Overview
Automated daily scraper for Tarrant County (Fort Worth/DFW) Foreclosure
Notices. Built 2026-10-01 directly on the mechanism proven working on
bexar-leads the same night after a multi-hour live investigation — see
that repo's commit history for the full root-cause story.

## Data Source
tarrant.tx.publicsearch.us — same PublicSearch.us vendor platform as
Bexar/Nueces/Dallas/Wilson, **but a different table layout**. Confirmed
live before building: Tarrant's FC listing has only 4 real columns
(Grantor, Sale Date [month/year only], Filed Date, Property Address) and
no document number or link anywhere in the row. Don't assume one county's
column shape applies to another — verify live first, every time.

## Mechanism (do not revert to a narrowed date range)
- `searchType=quickSearch` + `instrumentDateRange` spanning the site's
  full index (`20000404` to ~180 days in the future), sorted desc.
  Narrowing this date range is dead on this platform family — confirmed
  independently on both bexar-leads and nueces-leads the same night.
  Pagination with early-stop against `known_docs` does the real bounding.
- `about:blank` reset before every navigation, "confirmed empty" requires
  both "No Results Found" and "Suggestions:" text. Both fixes for the
  same React-SPA client-side-route race condition found on nueces-leads
  and bexar-leads.

## v1.0 scope — what's NOT built yet
- ENRICHMENT ADDED 2026-12-02 (`scraper/tad_enrich.py`): TAD certified roll via the City of Fort Worth's
  public CAD_PARCELS_VIEW ArcGIS layer (testmapit.fortworthtexas.gov, verified live, where= queries work, no login).
  Fills prop_id, appraised_value, mail_addr, absentee, year_built, arv_sqft, deed_date, legal_desc, and the
  address when the notice had none (owner-name match, single single-family parcel only; flagged in `enrich_source`).
  Still no loan amount or lender. If that "test" host ever disappears, find the production CAD_PARCELS_VIEW URL.
- `doc_number` is a synthetic id (filed date + hash of grantor+address),
  not a real county document number — the listing exposes none. Revisit
  if a per-doc detail page turns out to be click-reachable after all.
- Pre-foreclosure (Appointment of Substitute Trustee equivalent) not
  built — FC/Foreclosure Notice discovery only so far.

## Clerk site blocks the robot (seen since 2026-12-10, confirmed 2026-12-17)
The robot gets Cloudflare's block page, so new filings are read by the user in their own Chrome
and loaded from `data/clerk_import/*.json` (`load_manual_clerk_imports`). Tool:
`../_tarrant_clerk_import.py` (dry run, then `--write --push`). Do not try to get around the block.

## GitHub Secrets Required
None yet — this source is public/unauthenticated as tested.
