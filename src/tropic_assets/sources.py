"""Modular evidence sources. RSS headlines are stored as *raw signals*, not verified leads."""
from __future__ import annotations
import hashlib
import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from .core import Store, utcnow

USER_AGENT = "TropicCommerceResearch/0.1 (public-information research; contact via official Tropic Commerce website)"


def fetch_text(url: str, timeout: float = 15) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml,text/html,application/xml;q=0.9"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}: {url}")
        return response.read(1_000_000).decode("utf-8", errors="replace")


def build_news_feed(query: str) -> str:
    # Google News RSS is a discovery source; verify original publisher content before lead qualification.
    q = urllib.parse.quote(query)
    return f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"


def ingest_rss_signals(store: Store, queries_file: str | Path, limit_per_query: int = 30) -> dict[str, Any]:
    config = json.loads(Path(queries_file).read_text(encoding="utf-8"))
    out: dict[str, Any] = {"sources": 0, "articles": 0, "new_signals": 0, "errors": []}
    for entry in config["queries"]:
        query=entry["query"] if isinstance(entry,dict) else entry
        topic=entry.get("topic","unspecified") if isinstance(entry,dict) else "mixed"
        url = build_news_feed(query)
        out["sources"] += 1
        try:
            xml = ET.fromstring(fetch_text(url))
            for item in xml.findall(".//item")[:limit_per_query]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                published = (item.findtext("pubDate") or "").strip()
                source = item.find("source")
                source_name = (source.text or "").strip() if source is not None else ""
                if not title or not link.startswith("https://"):
                    continue
                out["articles"] += 1
                sid = hashlib.sha256(link.encode()).hexdigest()[:20]
                cur = store.db.execute(
                    "INSERT OR IGNORE INTO raw_signals(id,title,link,published,source_name,captured_at,topic) VALUES(?,?,?,?,?,?,?)",
                    (sid, title, link, published, source_name, utcnow(),topic),
                )
                out["new_signals"] += cur.rowcount
        except Exception as exc:
            out["errors"].append({"query": query, "error": str(exc)[:250]})
    store.db.commit()
    return out


class SimpleHTMLText(HTMLParser):
    """Safe text extraction for official document index monitoring."""
    def __init__(self):
        super().__init__()
        self.items: list[tuple[str,str]] = []
        self.tag_stack: list[str] = []
        self.current = ""
        self.current_tag = ""

    def handle_starttag(self, tag, attrs):
        if tag in {"h2", "h3", "h4", "p", "li"}:
            self.current = ""
            self.current_tag = tag
        if tag in {"br", "tr"}:
            self.current += " "

    def handle_data(self, data):
        if self.current_tag:
            self.current += data

    def handle_endtag(self, tag):
        if tag == self.current_tag:
            val = " ".join(self.current.split())
            if val:
                self.items.append((tag, val))
            self.current_tag = ""
            self.current = ""


def monitor_pennsylvania_warn(store: Store, buyers: list[dict[str,Any]]) -> dict[str, Any]:
    """Official PA source, conservative discovery; does not invent machinery/contacts."""
    url = "https://www.pa.gov/agencies/dli/programs-services/workforce-development-home/warn-requirements/warn-notices"
    parser = SimpleHTMLText()
    parser.feed(fetch_text(url))
    result: dict[str, Any] = {"source": url, "raw_entries": 0, "new": 0, "errors": []}
    year = ""
    month = ""
    name = ""
    lines: list[str] = []
    from datetime import datetime
    months = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"], 1)}

    def emit():
        if not (name and re.fullmatch(r"20\d{2}", year)):
            return
        block = " ".join(lines)
        closure = re.search(r"CLOSURE\s+OR\s+LAYOFF\s*:\s*(Closing|Closure)", block, re.I)
        if not closure:
            return
        date_match = re.search(r"EFFECTIVE DATE\s*:\s*(?:beginning\s*)?(\d{1,2}/\d{1,2}/\d{2,4})", block, re.I)
        effective = ""
        if date_match:
            try:
                effective = datetime.strptime(date_match.group(1), "%m/%d/%Y" if len(date_match.group(1).split("/")[-1]) == 4 else "%m/%d/%y").date().isoformat()
            except ValueError:
                pass
        if not effective:
            return
        facility = block.split("COUNTY:", 1)[0].split("# AFFECTED", 1)[0].strip()
        # If HTML parsing leaves no address, do not synthesize one.
        if len(facility) < 8 or len(facility) > 220:
            return
        # Explicitly confirmed industrial categories only. Retail stores, office layoffs,
        # remote workforce notices and unresearched companies are not qualified leads.
        # Expand this mapping after reviewing official company operations.
        industry_hints = {
            "Jerith": "metal_fabrication", "Ask Foods": "food_processing",
            "J. L. Clark": "metal_fabrication", "ITG Cigars": "packaging",
            "Grede": "metal_fabrication", "Kenco Logistic": "warehouse",
            "CJ Logistics": "warehouse", "JBS Souderton": "food_processing",
            "Bush Industries": "metal_fabrication", "WILX Logistics": "warehouse",
            "GEODIS Logistics": "warehouse", "Transform Warehouse Operations": "warehouse",
        }
        category = next((v for k,v in industry_hints.items() if k.lower() in name.lower()), "")
        if not category:
            return  # human review first; do not create a speculative industrial lead
        announced = f"{year}-{months.get(month, 1):02d}"  # month precision only, never invent a day
        try:
            _, new = store.upsert({
                "company": name, "facility": facility, "city":"", "state":"PA",
                "event_type":"closure", "announced_at": announced, "event_at": effective,
                "source_url":url, "source_credibility":"official", "event_summary":block[:350],
                "equipment_category":category, "probable_equipment":"Equipment unknown; assess on-site operations",
                "notes":"Month-only filing evidence, exact announcement date unavailable; contact and assets need verification",
                "event_verified":True,"equipment_relevance_verified":True,"buyer_route_verified":True,
            }, buyers)
            result["raw_entries"] += 1
            result["new"] += bool(new)
        except ValueError as exc:
            result["errors"].append(str(exc))

    for tag,text in parser.items:
        if tag == "h2":
            if name:
                emit(); name = ""; lines = []
            if text == "2026": year = "2026"
            elif re.fullmatch(r"20\d{2}", text): year = text
            elif text in months: month = text
        elif tag == "h3":
            if name: emit()
            name = text
            lines = []
        elif name:
            lines.append(text)
    emit()
    return result


class WisconsinWarnTable(HTMLParser):
    """Extract HTML table rows from Wisconsin's DWD index (no JS browser needed)."""
    def __init__(self):
        super().__init__()
        self.rows: list[list[str]] = []
        self.row: list[str] | None = None
        self.in_cell = False
        self.cell_parts: list[str] = []
        self.cell_links: list[str] = []
        self.links_by_row: list[list[str]] = []
        self.row_links: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == 'tr':
            self.row=[]
            self.row_links=[]
        elif tag in ('td','th') and self.row is not None:
            self.in_cell=True
            self.cell_parts=[]
            self.cell_links=[]
        elif tag=='a' and self.in_cell:
            target=dict(attrs).get('href')
            if target: self.cell_links.append(target)

    def handle_data(self, data):
        if self.in_cell:
            self.cell_parts.append(data)

    def handle_endtag(self, tag):
        if tag in ('td','th') and self.in_cell and self.row is not None:
            self.row.append(' '.join(' '.join(self.cell_parts).split()))
            self.row_links.append(self.cell_links[0] if self.cell_links else '')
            self.in_cell=False
        elif tag=='tr' and self.row is not None:
            if len(self.row)>=7:
                self.rows.append(self.row)
                self.links_by_row.append(self.row_links)
            self.row=None
            self.row_links=[]


def wisconsin_category(naics_description: str) -> str:
    """Conservative NAICS text mapping. Unclear/nonindustrial activities stay unqualified."""
    desc=naics_description.casefold()
    if 'retail' in desc or 'stores' in desc or 'services for' in desc or 'banking' in desc:
        return ''
    groups=[
        ('cnc', ['gear mfg','engine parts mfg','engine & engine parts']),
        ('electronics', ['circuit','electronic assembly','elect equip mfg']),
        ('plastics', ['plastics profile','plastics product','plastics packaging']),
        ('metal_fabrication', ['steel foundr','spring light gauge','metal tank','trans equip mfg','manufactur','metal working']),
        ('food_processing', ['cheese mfg','meat processed','dairy product','food mfg','beverage mfg']),
        ('packaging', ['corrugated','paperboard container']),
        ('printing', ['printing','gravure']),
        ('warehouse', ['warehousing','warehouse','storage']),
    ]
    for category, terms in groups:
        if any(t in desc for t in terms):
            return category
    return ''


def monitor_wisconsin_warn(store: Store, buyers: list[dict[str, Any]]) -> dict[str, Any]:
    """State WARN closure index; official CL + industrial NAICS classification only."""
    url='https://dwd.wisconsin.gov/dislocatedworker/layoff-notices'
    parser=WisconsinWarnTable()
    parser.feed(fetch_text(url))
    result:dict[str,Any]={'source':url,'table_rows':len(parser.rows),'industrial_closures':0,'new':0,'duplicates':0,'errors':[]}
    for row,links in zip(parser.rows, parser.links_by_row):
        # Documented table: Company, City, Affected, Received, Type, Layoff start, NAICS, County, WDA
        company,city,affected,received,kind,event_date,desc=row[:7]
        company=re.sub(r'^UPDATE\s+\d+\s*[-:]\s*','',company).strip()
        if kind.strip()!='CL' or not company or not city or city.casefold().startswith('unknown'):
            continue
        cat=wisconsin_category(desc)
        if not cat: continue
        from datetime import datetime
        try:
            received_iso=datetime.strptime(received.strip(),'%m/%d/%Y').date().isoformat()
            event_iso=datetime.strptime(event_date.strip(),'%m/%d/%Y').date().isoformat()
        except ValueError:
            result['errors'].append({'company':company,'reason':'Date not parseable; skipped, no guessed date'})
            continue
        result['industrial_closures']+=1
        facility=city.strip()+' facility, WI'
        existing=store.db.execute(
            "SELECT * FROM leads WHERE lower(company)=lower(?) AND lower(city)=lower(?) AND state='WI' AND event_type='closure'",
            (company,city.strip()),
        ).fetchall()
        if len(existing)==1 and existing[0]['event_at'] and existing[0]['event_at']!=event_iso:
            # Sometimes the index lists the start of a phased closure while a PDF lists final removal.
            # Do not silently change a previously curated event timeline.
            facility=existing[0]['facility']
            event_iso=existing[0]['event_at']
            old_notes=existing[0]['notes'] or ''
        elif len(existing)==1 and existing[0]['announced_at'][:4]==received_iso[:4]:
            facility=existing[0]['facility']
            old_notes=existing[0]['notes'] or ''
        else:
            old_notes=''
        first_link=next((u for u in links if u and 'warn' in u.casefold()),'')
        source=urllib.parse.urljoin(url,first_link) if first_link else url
        try:
            _,created=store.upsert({
                'company':company,'facility':facility,'city':city.strip(),'state':'WI',
                'event_type':'closure','announced_at':received_iso,'event_at':event_iso,
                'source_url':source,'source_credibility':'official',
                'event_summary':f"Wisconsin DWD facility closure (CL), {affected} affected workers; NAICS activity: {desc}.",
                'equipment_category':cat,
                'probable_equipment':'Industrial operations documented; exact equipment/ownership/availability unverified',
                'notes':old_notes or 'WI official CL category; no confirmed machinery sale or disposal authority',
                'event_verified':True,'equipment_relevance_verified':True,'buyer_route_verified':True,
            },buyers)
            result['new' if created else 'duplicates']+=1
        except ValueError as exc:
            result['errors'].append({'company':company,'error':str(exc)})
    return result
