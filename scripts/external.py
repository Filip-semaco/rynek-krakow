#!/usr/bin/env python3
"""Drugie źródło danych: liczba lokali dostępnych wg portali (rynekpierwotny.pl, strona Skanski).
 - `external`: dla inwestycji, których plik cenowy zawiera cały budynek – wartość z portalu JEST dostępnością
   (zapis do data/external/<id>.json).
 - `verify`: dla pozostałych – niezależna kontrola liczby lokali z pliku (zapis do data/verify/<id>.json).
   Zapisujemy też odczyt każdego adresu osobno, żeby było widać skąd wzięła się suma."""
import json, re, urllib.request, datetime as dt
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "config" / "investments.json").read_text("utf-8"))
OUT = ROOT / "data" / "external"
VER = ROOT / "data" / "verify"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
DEFAULT_PATTERNS = CFG.get("verify_patterns", [])

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "pl-PL,pl;q=0.9", "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "ignore")

def read_url(url, patterns, count_patterns=()):
    try:
        html = re.sub(r"<[^>]+>", " ", get(url)); html = re.sub(r"\s+", " ", html)
    except Exception as e:
        return None, "błąd: " + repr(e)[:80]
    for pat in patterns:
        m = re.search(pat, html, re.I)
        if m: return int(m.group(1)), None
    for pat in count_patterns:
        n = len(re.findall(pat, html, re.I))
        if n: return n, None
    return None, "brak dopasowania; fragment: " + html[:160]

TOTAL_PAT = r"cała inwestycja składa się z (\d+) lokali"
def read_total(url):
    try:
        html = re.sub(r"<[^>]+>", " ", get(url)); html = re.sub(r"\s+", " ", html)
    except Exception:
        return None
    m = re.search(TOTAL_PAT, html, re.I)
    return int(m.group(1)) if m else None

def load(f):
    return json.loads(f.read_text("utf-8")) if f.exists() else {}

def save(f, d):
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(d, ensure_ascii=False, indent=0), "utf-8")

STATUS = ROOT / "data" / "status"
CARD = re.compile(r"(Dostępne|Rezerwacja|Sprzedane)\s+[^<>]{0,40}?Mieszkanie nr (\d+)", re.I)

def text_of(url):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", get(url)))

def read_status(inv, conf, today):
    """Status mieszkań ze strony dewelopera. Tryby:
    - domyślny: strony listy z kartami „<status> … Mieszkanie nr N” (Belcanto, /page=N),
    - "pages": osobna strona każdego mieszkania (url_tpl z {n}, zakres range), status z jej treści (Bryksy),
    - "count": jedna lista ofert; liczymy wystąpienia słów statusu (Noho Monument: Wolne / Rezerwacja);
      lokale sprzedane nie są pokazywane, więc sprzedane = liczba lokali w inwestycji − wolne − rezerwacje."""
    import time
    mode = conf.get("mode", "cards")
    if mode == "count":
        try:
            t = text_of(conf["url"])
        except Exception as e:
            print(inv["id"], "status !!", repr(e)[:80]); return
        av = len(re.findall(conf["available_word"], t)); rs = len(re.findall(conf["reserved_word"], t))
        tot = inv.get("total_units")
        if not av and not rs: print(inv["id"], "status: brak odczytu"); return
        rec = {"total": tot, "available": av, "reserved": rs, "sold": tot - av - rs, "excluded": 0, "mode": "count"}
        f = STATUS / f"{inv['id']}.json"; s = load(f); s[today] = rec; save(f, s)
        print(inv["id"], "status", rec); return
    st = {}
    if mode == "regex":
        # jedna strona z listą lokali: identyfikator, metraż, status, cena, cena za m² (Q3D Locum)
        try:
            t = text_of(conf["url"])
        except Exception as e:
            print(inv["id"], "status !!", repr(e)[:80]); return
        num = lambda x: float(x.replace(" ", "").replace(",", "."))
        units = {}
        for m in re.finditer(conf["regex"], t):
            units[m.group("id")] = (num(m.group("area")), m.group("status"), num(m.group("price")), num(m.group("ppm2")))
        if not units: print(inv["id"], "status: brak odczytu"); return
        mp = {"Wolne": "Dostępne", "Rezerwacja": "Rezerwacja", "Sprzedane": "Sprzedane"}
        st = {k: mp.get(v[1], v[1]) for k, v in units.items()}
        # migawka cen (lokale w ofercie: wolne + rezerwacje) dla inwestycji bez pliku jawności cen
        if inv.get("source") == "site":    # tylko gdy deweloper nie ma pliku jawności cen
            snapf = ROOT / "data" / "snapshots" / f"{inv['id']}.json"; sn = load(snapf)
            sn[today] = [[a, p2, pr] for a, stt, pr, p2 in units.values() if mp.get(stt) != "Sprzedane"]
            save(snapf, sn)
    elif mode == "pages":
        rx = re.compile(conf.get("status_regex", r"\b(Dostępne|Zarezerwowane|Sprzedane)\b"))
        miss = []
        for n in range(conf["range"][0], conf["range"][1] + 1):
            try:
                t = text_of(conf["url_tpl"].format(n=n))
            except Exception:
                miss.append(n); continue
            # status lokalu stoi przy jego nagłówku; bierzemy pierwsze wystąpienie po numerze lokalu
            k = t.find(conf.get("anchor", "").format(n=n)) if conf.get("anchor") else 0
            m = rx.search(t, max(k, 0))
            if m: st[n] = {"Zarezerwowane": "Rezerwacja", "Dostępne": "Dostępne", "Sprzedane": "Sprzedane"}.get(m.group(1), m.group(1))
            else: miss.append(n)
            time.sleep(conf.get("delay", 0.3))
        print(inv["id"], "strony bez statusu:", len(miss), miss[:10])
    else:
        for n in range(1, conf.get("max_pages", 12) + 1):
            try:
                t = text_of(conf["url_tpl"].format(n=n))
            except Exception as e:
                print(inv["id"], "status !!", n, repr(e)[:80]); break
            found = {int(m.group(2)): m.group(1).capitalize() for m in CARD.finditer(t)}
            new = {k: v for k, v in found.items() if k not in st}
            if not new: break
            st.update(new)
    if not st: print(inv["id"], "status: brak odczytu"); return
    ex = set(conf.get("exclude", []))
    st = {(int(re.sub(r"\D", "", str(k)) or 0) if mode != "regex" else k): v for k, v in st.items()}
    hidden = conf.get("hidden_sold") and isinstance(inv.get("total_units"), int)
    rec = {"total": (inv.get("total_units") if (mode == "pages" or hidden) and isinstance(inv.get("total_units"), int) else len(st)), "read": len(st),
           "available": sum(1 for k, v in st.items() if v == "Dostępne"),
           "reserved": sum(1 for k, v in st.items() if v == "Rezerwacja"),
           # strona nie pokazuje sprzedanych lokali: sprzedane = lokale w inwestycji − lokale widoczne na stronie
           "sold": sum(1 for k, v in st.items() if v == "Sprzedane" and k not in ex) + (inv["total_units"] - len(st) if hidden else 0),
           "excluded": len(ex),
           "sold_nr": sorted(k for k, v in st.items() if v == "Sprzedane" and k not in ex),
           "reserved_nr": sorted(k for k, v in st.items() if v == "Rezerwacja")}
    f = STATUS / f"{inv['id']}.json"; s = load(f); s[today] = rec; save(f, s)
    print(inv["id"], "status", {k: rec[k] for k in ("total", "available", "reserved", "sold")})

def main():
    today = dt.date.today().isoformat()
    for inv in CFG["investments"]:
        if inv.get("status_site"):
            read_status(inv, inv["status_site"], today)
        ext, ver = inv.get("external"), inv.get("verify")
        if not ext and not ver: continue
        conf = ext or ver
        pats = conf.get("patterns") or DEFAULT_PATTERNS
        parts, errs = {}, {}
        for url in conf["urls"]:
            v, err = read_url(url, pats, conf.get("count_patterns", ()))
            if v is None: errs[url] = err; print(inv["id"], "!!", url, err)
            else: parts[url] = v; print(inv["id"], v, url)
        if not parts: continue
        if ext:
            # dostępność = pierwszy adres z odczytem (zachowanie dotychczasowe)
            f = OUT / f"{inv['id']}.json"; s = load(f)
            s[today] = parts[next(u for u in conf["urls"] if u in parts)]
            save(f, s)
            total = s[today]
        else:
            total = sum(parts.values())
        f = VER / f"{inv['id']}.json"; s = load(f)
        s[today] = {"total": total, "parts": parts, "mode": "primary" if ext else "sum"}
        tots = [read_total(u) for u in conf["urls"] if "rynekpierwotny" in u]
        if tots and all(t is not None for t in tots): s[today]["units_total"] = sum(tots)
        if errs: s[today]["errors"] = errs
        save(f, s)

if __name__ == "__main__":
    main()
