"""Tarrant Appraisal District parcel enrichment (owner, situs, value, mailing address, year built, living area, deed date).

Source: City of Fort Worth's public CAD_PARCELS_VIEW layer (TAD certified roll, all of Tarrant County). Verified live 2026-12-02:
https://testmapit.fortworthtexas.gov/ags/rest/services/Basemaps/CAD_PARCELS_VIEW/MapServer/0  (supports where= queries, no login).
Matching: (1) the notice's property address -> SITUS_ADDR; (2) when the notice has no address, the grantor name -> OWNER_NAME,
accepted only when it resolves to exactly one single-family parcel (homestead preferred). Everything is best-effort and never raises.
"""
import json, re, time, urllib.parse, urllib.request

BASE = "https://testmapit.fortworthtexas.gov/ags/rest/services/Basemaps/CAD_PARCELS_VIEW/MapServer/0/query"
FIELDS = ("SITUS_ADDR,OWNER_NAME,OWNER_ADDRESS,OWNER_CITY_ST,OWNER_ZIP_CODE,MARKET_VALUE,APPRAISED_VALUE,LAND_VAL,IMPR_VAL,YR_BUILT,"
          "LIVING_AREA,DEED_DATE,EXEMPTION_CODE,STATE_USE_CODE,TAX_YEAR,ACCOUNT,PARCEL_LEGAL_DESCRIPTION,CITYNAME,Situs_ZipCode")
SUFFIXES = {"ST","STREET","DR","DRIVE","LN","LANE","CT","COURT","TRL","TRAIL","RD","ROAD","CIR","CIRCLE","BLVD","BOULEVARD","AVE","AVENUE",
            "PL","PLACE","TER","TERRACE","PKWY","PARKWAY","HWY","HIGHWAY","WAY","LOOP","CV","COVE","PT","POINT","RDG","RIDGE","SQ","SQUARE",
            "HTS","HEIGHTS","XING","CROSSING","PASS","PATH","RUN","BND","BEND","CRK","CREEK","GLN","GLEN","VLY","VALLEY","TRCE","TRACE","ROW","WALK"}
NAME_NOISE = {"JR", "SR", "II", "III", "IV", "ETAL", "ET", "AL", "EST", "ESTATE", "OF", "THE", "UX", "VIR", "AND", "LLC", "INC", "TRUST"}


# 2026-12-10 circuit breaker: the Fort Worth "test" host started hanging and every unmatched record
# (hundreds, retried each run) burned 3 x 60s, so the job hit its 60-minute limit AFTER the scrape
# had already finished and records were never saved. Cap total enrichment time and bail on a dead host.
TOTAL_BUDGET_SEC = 300      # whole enrichment pass
MAX_CONSEC_FAILS = 4        # this many failed queries in a row = host is down, stop trying
_state = {"start": None, "fails": 0, "tripped": False}


def _q(where, retries=2):
    if _state["start"] is None:
        _state["start"] = time.time()
    if _state["tripped"]:
        return None
    if time.time() - _state["start"] > TOTAL_BUDGET_SEC:
        _state["tripped"] = True
        print(f"TAD enrichment: {TOTAL_BUDGET_SEC}s budget used up, skipping the rest until next run")
        return None
    params = urllib.parse.urlencode({"where": where, "outFields": FIELDS, "returnGeometry": "false", "f": "json", "resultRecordCount": 50})
    err = None
    for _ in range(retries):
        try:
            req = urllib.request.Request(BASE + "?" + params, headers={"User-Agent": "Mozilla/5.0"})
            d = json.load(urllib.request.urlopen(req, timeout=20))
            if "error" in d:
                err = d["error"]; time.sleep(2); continue
            _state["fails"] = 0
            return [f["attributes"] for f in d.get("features", [])]
        except Exception as e:  # noqa: BLE001
            err = e; time.sleep(2)
    _state["fails"] += 1
    if _state["fails"] >= MAX_CONSEC_FAILS:
        _state["tripped"] = True
        print(f"TAD enrichment: host failed {MAX_CONSEC_FAILS} queries in a row ({err}), skipping the rest until next run")
    return None


def _esc(s):
    return s.replace("'", "''")


def _tok(s):
    return re.findall(r"[A-Z0-9]+", (s or "").upper())


def _name_tokens(s):
    return [t for t in _tok(s) if len(t) > 1 and t not in NAME_NOISE]


def _by_address(addr, owner):
    t = _tok(addr)
    if len(t) < 2 or not t[0].isdigit():
        return None
    suffix = t[-1] if t[-1] in SUFFIXES else None
    core = t[:-1] if suffix else t
    while core and core[-1] in ("E", "W", "N", "S") and len(core) > 2:  # trailing direction
        core = core[:-1]
    rows = _q("SITUS_ADDR LIKE '" + _esc(" ".join(core)) + "%'")
    if not rows:
        return None
    if suffix:
        s1 = [r for r in rows if _tok(r.get("SITUS_ADDR"))[-1:] and _tok(r["SITUS_ADDR"])[-1][:2] == suffix[:2]]
        rows = s1 or rows
    # house number must match exactly
    rows = [r for r in rows if _tok(r.get("SITUS_ADDR"))[:1] == [t[0]]]
    if len(rows) > 1:
        on = set(_name_tokens(owner))
        ov = [r for r in rows if on & set(_name_tokens(r.get("OWNER_NAME")))]
        rows = ov or rows
    accts = {r.get("ACCOUNT") for r in rows}
    return rows[0] if len(accts) == 1 else None


def _by_owner(owner):
    nt = _name_tokens(owner)
    if len(nt) < 2:
        return None
    rows = _q("OWNER_NAME LIKE '" + _esc(" ".join(nt[:2])) + "%'")
    if not rows:
        return None
    sfr = [r for r in rows if (r.get("STATE_USE_CODE") or "").startswith("A")]
    hs = [r for r in sfr if "HS" in (r.get("EXEMPTION_CODE") or "")]
    # every name token in the notice must appear in the roll owner
    def ok(r):
        return set(nt) <= set(_name_tokens(r.get("OWNER_NAME"))) | set(nt[2:])
    for pool in (hs, sfr):
        pool = [r for r in pool if ok(r)]
        if len({r.get("ACCOUNT") for r in pool}) == 1:
            return pool[0]
    return None


def _fmt_mail(m):
    a = (m.get("OWNER_ADDRESS") or "").strip(); cs = (m.get("OWNER_CITY_ST") or "").strip(); z = (m.get("OWNER_ZIP_CODE") or "").strip()
    return " ".join(x for x in (a, cs, z) if x)


def enrich_record(r):
    """Fill r in place; returns 'addr' / 'owner' / None."""
    if r.get("prop_id") and r.get("appraised_value"):
        return None
    addr = (r.get("address") or "").strip()
    how = None
    m = None
    try:
        if addr:
            m = _by_address(addr, r.get("owner")); how = "addr" if m else None
        if not m and not addr and r.get("owner"):
            m = _by_owner(r["owner"]); how = "owner" if m else None
    except Exception:  # noqa: BLE001
        m = None
    if not m:
        return None
    situs = (m.get("SITUS_ADDR") or "").strip()
    if not addr and situs:
        r["address"] = situs
        r["city"] = (m.get("CITYNAME") or "").title()
        r["zip"] = (m.get("Situs_ZipCode") or "")[:5]
    r["prop_id"] = str(m.get("ACCOUNT") or "")
    if m.get("MARKET_VALUE"):
        r["appraised_value"] = str(m["MARKET_VALUE"])
    if m.get("LAND_VAL"):
        r["land_value"] = str(m["LAND_VAL"])
    if m.get("IMPR_VAL"):
        r["improvement_value"] = str(m["IMPR_VAL"])
    mail = _fmt_mail(m)
    if mail:
        r["mail_addr"] = mail
        r["absentee"] = bool(situs) and _tok(m.get("OWNER_ADDRESS"))[:3] != _tok(situs)[:3]
    if m.get("YR_BUILT"):
        r["year_built"] = m["YR_BUILT"]
    if m.get("LIVING_AREA"):
        r["arv_sqft"] = m["LIVING_AREA"]
    if m.get("DEED_DATE"):
        try:
            import datetime
            r["deed_date"] = datetime.datetime.utcfromtimestamp(m["DEED_DATE"] / 1000).strftime("%m/%d/%Y") if isinstance(m["DEED_DATE"], (int, float)) else str(m["DEED_DATE"])
        except Exception:  # noqa: BLE001
            pass
    if m.get("PARCEL_LEGAL_DESCRIPTION"):
        r["legal_desc"] = m["PARCEL_LEGAL_DESCRIPTION"]
    r["enrich_source"] = "TAD:" + how + ("(owner-name match, verify)" if how == "owner" else "")
    return how
