from io import BytesIO
from pypdf import PdfReader
import time
import json
import os
import re
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse
import requests
import urllib3
from bs4 import BeautifulSoup

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

OUTPUT_FILE = "oduller.json"
MANUAL_FILE = "manuel_oduller.json"
PENDING_FILE = "kontrol_bekleyen_oduller.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

# Normalize edilmiş (Türkçe aksansız küçük harf) ay isimleri
MONTHS_MAP = {
    "ocak": "01", "subat": "02", "mart": "03", "nisan": "04",
    "mayis": "05", "haziran": "06", "temmuz": "07", "agustos": "08",
    "eylul": "09", "ekim": "10", "kasim": "11", "aralik": "12",
    "january": "01", "february": "02", "march": "03", "april": "04",
    "may": "05", "june": "06", "july": "07", "august": "08",
    "september": "09", "october": "10", "november": "11", "december": "12",
    "jan": "01", "feb": "02", "mar": "03", "apr": "04",
    "jun": "06", "jul": "07", "aug": "08", "sep": "09", "sept": "09",
    "oct": "10", "nov": "11", "dec": "12",
}
MONTH_PAT = "|".join(sorted(MONTHS_MAP.keys(), key=len, reverse=True))

# URL, link metni veya başlıkta geçerse kesinlikle elenecek ifadeler (normalize edilmiş)
NON_CALL_URL_TITLE_KEYWORDS = (
    "toren",
    "kazanan",
    "sahipleri",
    "sahibi",
    "secildi",
    "layik goruldu",
    "sonuclari",
    "sonuclandi",
    "winner",
    "recipient",
    "laureate",
    "awardee",
    "ceremony",
    "expressions-interest",
    "expressions of interest",
    "president-european",
    "president of the",
    "eic-board",
    "vacancy",
    "recruitment",
    "career",
    "akademik-takvim",
    "akademik takvim",
    "etkinliginde",
    "yer-aldi",
    "yer aldi",
    "bir-araya-geldi",
    "bir araya geldi",
    "symposium",
    "sempozyum",
    "info-session",
    "info session",
    "/events/",
    "webinar",
    "panelde",
    "charge-show",
    "charge show",
    "yonetmeligi",
    "yonetmelik",
    "work-programme",
    "work programme",
    "roc_horizon",
    "aci-kaybimiz",
    "aci kaybimiz",
    "taziye",
    "bassagligi",
    "is-ilani",
    "is ilani",
    "anma-gunu",
    "anma gunu",
    "anma-etkinligi",
    "mutlu-yillar",
)

# Sayfanın ilk 600 karakterlik giriş metninde geçerse haber/tören duyurusu sayılacak ifadeler
NON_CALL_BODY_OPENING_KEYWORDS = (
    "odul toreni",
    "odulleri toreni",
    "odul kazanan",
    "odul almaya hak kazanan",
    "odul sahipleri",
    "sahiplerini buldu",
    "layik goruldu",
    "tebrik eder",
    "torenimize",
    "call for expressions of interest",
    "konusmaci olarak yer aldi",
    "etkinliginde yer aldi",
    "bir araya geldi",
)

# Bir sayfanın gerçekten başvuru çağrısı sayılması için metinde en az birinin geçmesi gereken kelimeler
APPLICATION_KEYWORDS = (
    "basvuru",
    "application",
    "nomination",
    "deadline",
    "son tarih",
    "apply now",
    "how to apply",
    "aday gosterme",
    "adaylik",
)

# Alt link keşfinde sadece yıl geçiyor diye alakasız etkinliklere gitmemek için ödül/çağrı sinyali
AWARD_LINK_SIGNAL_KEYWORDS = (
    "odul",
    "award",
    "prize",
    "medal",
    "madalya",
    "basvuru",
    "cagri",
    "aday",
    "nomination",
    "apply",
    "call",
    "bagep",
    "gebip",
)

# İleri tarih / esnek ifade adaylarının yakın çevresinde geçerse bitiş tarihi sayılmayacak kelimeler
NON_DEADLINE_CONTEXT_KEYWORDS = (
    "toren",
    "ceremony",
    "juri",
    "jury",
    "degerlendirme",
    "evaluation",
    "sonuc",
    "result",
    "hearing",
    "shortlist",
    "finalist",
    "winner",
    "laureate",
    "announce",
    "kazanan",
    "odul sahibi",
    "duyurul",
    "aciklan",
)

AMS_EXCLUDE_TITLE_KEYWORDS = (
    "fellowship",
    "internship",
    "scholarship",
    "travel grant",
    "mass media",
    "congressional",
    "summer program",
)

CLOSED_PHRASES = (
    "call for application is now closed",
    "call for applications is now closed",
    "call is now closed",
    "applications are now closed",
    "applications are closed",
    "submissions are closed",
    "basvurular sona ermistir",
    "basvurular kapanmistir",
    "basvurularimiz sonlanmistir",
    "basvurular sonlanmistir",
    "basvuru suresi dolmustur",
    "basvuru suresi sona ermistir",
)

# Yan/alt haber ve etkinlik bloklarını elemek için başlık kalıpları (normalize edilmiş)
NOISE_SECTION_HEADINGS = (
    "diger haberler",
    "the latest",
    "son duyurular",
    "son makaleler",
    "son haberler",
    "ilgili yazilar",
    "ilgili haberler",
    "benzer haberler",
    "recent posts",
    "latest news",
    "related news",
    "other news",
    "previous editions",
)
NOISE_SECTION_EXACT_HEADINGS = {
    "news",
    "events",
    "haberler",
    "etkinlikler",
    "son duyurular son makaleler",
}

NOISE_ATTR_RE = re.compile(
    r"(?:^|[-_\s])(sidebar|side-bar|widget|related-posts|related-news|latest-news|"
    r"other-news|recent-posts|recent-news|diger-haber|son-duyuru|son-haber|son-makale|"
    r"previous-edition|cookie|breadcrumb|share-buttons|social-links|navbar|topbar|"
    r"comments?|pager|pagination)(?:$|[-_\s])",
    re.I,
)
WRAPPER_GUARD_RE = re.compile(r"(with-sidebar|has-sidebar|no-sidebar|page-wrapper|site-content|layout)", re.I)

# Takip edilecek tüm akademik ödül kaynakları
AWARD_SOURCES = [
    # TÜBA
    {"kurum": "TÜBA", "ad": "TÜBA Ödülleri", "url": "https://www.tuba.gov.tr/tr/tuba-odulleri", "hub": True},
    # TÜBİTAK
    {"kurum": "TÜBİTAK", "ad": "TÜBİTAK Kurumsal Ödüller", "url": "https://tubitak.gov.tr/tr/kurumsal/oduller", "hub": True},
    {"kurum": "TÜBİTAK", "ad": "TÜBİTAK Bilim ve Toplum Ödülleri", "url": "https://tubitak.gov.tr/tr/destekler/bilim-toplum", "hub": True, "keywords": ["odul"]},
    # YÖK
    {"kurum": "YÖK", "ad": "YÖK Üstün Başarı Ödülleri", "url": "https://proje.yok.gov.tr/tr/page/621", "prefer_self": True},
    # BAGEP
    {"kurum": "BAGEP", "ad": "Bilim Akademisi BAGEP Ödülleri", "url": "https://bilimakademisi.org/bagep/"},

    # Diğer Vakıf ve Kurum Ödülleri
    {"kurum": "Diğer", "ad": "L'Oréal-UNESCO Türkiye Ulusal Programı", "url": "https://www.forwomeninscience.com/authority/turkey---national-program", "hub": True, "keywords": ["discover", "know more", "challenge", "apply"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "L'Oréal-UNESCO Uluslararası Ödülleri", "url": "https://www.forwomeninscience.com/authority/international-awards", "hub": True, "keywords": ["discover", "know more", "challenge", "apply"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "ODTÜ Parlar Vakfı Ödülleri", "url": "https://parlar.org.tr/sayfa-odul-basvurulari-10", "prefer_self": True},
    {"kurum": "Diğer", "ad": "ODTÜ Parlar Duyurular", "url": "https://parlar.org.tr/duyurular", "hub": True, "keywords": ["odul"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "Rahmi M. Koç Bilim Madalyası", "url": "https://bilimmadalyasi.ku.edu.tr/", "hub": True, "keywords": ["basvuru", "aday", "nomination", "apply", "takvim", "calendar"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "İlim Yayma Ödülleri", "url": "https://www.ilimyaymaodulleri.org/", "hub": True, "keywords": ["basvuru", "takvim", "duyuru"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "Elginkan Vakfı Ödülleri", "url": "https://www.elginkanvakfi.org.tr/", "hub": True, "keywords": ["odul"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "TGC Sedat Simavi Ödülleri", "url": "https://www.tgc.org.tr/oduller/sedat-simavi-odulleri.html", "hub": True, "keywords": ["simavi"], "allow_domain": True},
    {
        "kurum": "Diğer",
        "ad": "EIC & EIT European Prize for Women Innovators",
        "url": "https://eic.ec.europa.eu/eic-prizes/european-prize-women-innovators-powered-eic-eit_en",
        "prefer_self": True,
        "exclude_keywords": [
            "call for expressions of interest",
            "citizens of one of the member states",
        ],
    },
    {"kurum": "Diğer", "ad": "TÜRKPATENT ISIF Uluslararası Buluş Ödülleri", "url": "https://isif.turkpatent.gov.tr/", "hub": True, "keywords": ["apply", "basvuru"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "IEEE Türkiye Bilim Ödülleri", "url": "https://www.ieee.org.tr/ieee-turkiye-bilim-odulleri/", "hub": True, "keywords": ["odul"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "IEEE Türkiye Duyurular", "url": "https://www.ieee.org.tr/", "hub": True, "keywords": ["odul"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "Kadir Has Ödülleri", "url": "https://www.khas.edu.tr/kadir-has-odulleri/", "hub": True, "keywords": ["odul"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "Kadir Has Ödülleri Portalı", "url": "https://odul.khas.edu.tr/", "prefer_self": True},
]


def utc_today_str():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def normalize_text(text):
    """Türkçe/İngilizce büyük-küçük harf ve aksan farklarını kaldırarak karşılaştırma metni üretir."""
    s = (text or "").replace("İ", "i").replace("I", "i").lower().replace("\u0307", "")
    return s.translate(str.maketrans("çğıöşü", "cgiosu"))


def normalize_url_key(url):
    return (url or "").strip().rstrip("/").lower()


def is_non_call_link(text, url=""):
    combined = normalize_text(f"{text} {url}")
    return any(k in combined for k in NON_CALL_URL_TITLE_KEYWORDS)


def is_valid_application_page(title, url, body_text, exclude_keywords=None):
    """Sayfanın tören/kazanan/etkinlik duyurusu değil, gerçek bir başvuru sayfası olduğunu doğrular."""
    if is_non_call_link(title, url):
        return False

    norm_body = normalize_text(body_text)

    if exclude_keywords and any(normalize_text(k) in norm_body for k in exclude_keywords):
        return False

    opening = norm_body[:600]
    if any(k in opening for k in NON_CALL_BODY_OPENING_KEYWORDS):
        return False

    if not any(k in norm_body for k in APPLICATION_KEYWORDS):
        return False

    return True


def _strip_noise_sections(soup):
    """Ana gövde içinde kalabilen 'Diğer Haberler', 'The Latest', 'Son Duyurular', 'News', 'Events' bloklarını temizler."""
    body = soup.body or soup
    total_len = max(len(body.get_text(" ", strip=True)), 1)

    # 1. Sınıf / id bazlı yan sütun ve haber kutularını temizle (ana sarmalayıcılara dokunma)
    candidates = list(soup.find_all(["div", "section", "ul"]))
    for el in candidates:
        if el.attrs is None:
            continue
        cls = " ".join(el.get("class") or [])
        el_id = el.get("id") or ""
        attr_str = f"{cls} {el_id}".strip()
        if not attr_str or WRAPPER_GUARD_RE.search(attr_str):
            continue
        if not NOISE_ATTR_RE.search(attr_str):
            continue
        if el.find("h1"):
            continue
        el_len = len(el.get_text(" ", strip=True))
        if el_len < total_len * 0.65:
            el.decompose()

    # 2. Başlık bazlı haber / etkinlik / önceki edisyon bloklarını temizle
    headings = list(soup.find_all(["h2", "h3", "h4", "h5"]))
    for h in headings:
        if h.attrs is None or h.parent is None:
            continue
        htext = normalize_text(" ".join(h.get_text(" ", strip=True).split())).strip(":-– ")
        if not htext or len(htext) > 45:
            continue
        is_noise_heading = (
            htext in NOISE_SECTION_EXACT_HEADINGS
            or any(htext.startswith(p) or p in htext for p in NOISE_SECTION_HEADINGS)
        )
        if not is_noise_heading:
            continue

        parent = h.parent
        # Uygun bir kutu (<section> veya <div>) ise ve içinde <h1> yoksa tüm bloğu sil
        if parent.name in ("section", "div") and not parent.find("h1"):
            parent_len = len(parent.get_text(" ", strip=True))
            if parent_len < total_len * 0.55:
                parent.decompose()
                continue

        # Değilse yalnızca başlığı ve bir sonraki liste/kutu kardeşini sil
        nxt = h.find_next_sibling()
        while nxt is not None and nxt.name in ("ul", "ol", "div", "article", "p"):
            if nxt.find("h1") or nxt.name == "h1":
                break
            nxt_len = len(nxt.get_text(" ", strip=True))
            if nxt_len >= total_len * 0.45:
                break
            following = nxt.find_next_sibling()
            nxt.decompose()
            if nxt.name in ("ul", "ol", "div"):
                nxt = following
                continue
            break
        h.decompose()


def extract_publication_date(raw_soup, cleaned_soup, today_str):
    """Meta etiketleri, JSON-LD, <time> ve ana başlık çevresinden sayfanın kendi yayın tarihini çıkarır."""
    candidates = []

    def add_if_valid(date_str):
        if date_str and "2024-01-01" <= date_str <= today_str:
            candidates.append(date_str)

    # 1. Meta etiketleri
    meta_selectors = [
        ("meta", {"property": "article:published_time"}),
        ("meta", {"name": "article:published_time"}),
        ("meta", {"name": "pubdate"}),
        ("meta", {"name": "publishdate"}),
        ("meta", {"name": "date"}),
        ("meta", {"itemprop": "datePublished"}),
        ("meta", {"property": "og:published_time"}),
    ]
    for tag_name, attrs in meta_selectors:
        tag = raw_soup.find(tag_name, attrs=attrs)
        if tag and tag.get("content"):
            for d in parse_tr_dates(tag["content"]):
                add_if_valid(d)
    if candidates:
        return candidates[0]

    # 2. JSON-LD datePublished
    for script in raw_soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw_js = script.string or script.get_text() or ""
        for m in re.findall(r'"datePublished"\s*:\s*"(20\d{2}-\d{2}-\d{2})', raw_js):
            add_if_valid(m)
    if candidates:
        return candidates[0]

    # 3. Temizlenmiş ana içerikteki <time datetime="...">
    scope = cleaned_soup.find("article") or cleaned_soup.find("main") or cleaned_soup
    for t_tag in scope.find_all("time", limit=3):
        dt_val = t_tag.get("datetime") or t_tag.get_text(" ", strip=True)
        for d in parse_tr_dates(dt_val):
            add_if_valid(d)
    if candidates:
        return candidates[0]

    # 4. <h1> hemen önündeki/sonrasındaki kısa yayın tarihi metni (örn. BAGEP "14 ARALIK 2026", IEEE "12/11/2026")
    h1 = scope.find("h1")
    if h1:
        nearby_parts = []
        prev_el = h1.find_previous_sibling()
        if prev_el:
            nearby_parts.append(prev_el.get_text(" ", strip=True))
        next_el = h1.find_next_sibling()
        for _ in range(2):
            if next_el is None:
                break
            txt = next_el.get_text(" ", strip=True)
            if len(txt) <= 120:
                nearby_parts.append(txt)
            next_el = next_el.find_next_sibling()

        # Üst kapsayıcı içindeki kısa tarih satırlarını da kontrol et (son tarih etiketi içerenleri hariç tut)
        skip_words = ("son basvuru", "deadline", "closing", "kadar", "bitis", "araliginda", "arasinda")
        for chunk in nearby_parts:
            if not chunk or len(chunk) > 160:
                continue
            norm_chunk = normalize_text(chunk)
            if any(w in norm_chunk for w in skip_words):
                continue
            for d in parse_tr_dates(chunk):
                add_if_valid(d)
        if candidates:
            return candidates[0]

    return None


def clean_soup(soup):
    for tag in soup.find_all(["header", "nav", "footer", "aside", "script", "style", "noscript", "form"]):
        tag.decompose()
    _strip_noise_sections(soup)
    return soup


def get_content_text(cleaned_soup):
    """Varsa <article>/<main>/.entry-content gövdesini önceliklendirerek temiz metin döndürür."""
    for sel in ("article", "main", ".entry-content", ".post-content", ".article-content", ".page-content"):
        node = cleaned_soup.select_one(sel)
        if node:
            txt = " ".join(node.get_text(" ", strip=True).split())
            if len(txt) >= 150:
                return txt
    return " ".join(cleaned_soup.get_text(" ", strip=True).split())


def expand_shared_year_ranges(norm_text):
    """'from 2 september until 1 december 2026' veya '1 - 31 agustos 2026' gibi aralıkları iki tam tarihe açar."""
    # Farklı aylar: "2 eylul - 1 aralik 2026", "from 2 september until 1 december 2026"
    s = re.sub(
        rf"(\b\d{{1,2}}\s+(?:{MONTH_PAT})\.?)\s*(?:[-–—]|to|until|through|ile|den|dan)\s*(\d{{1,2}}\s+(?:{MONTH_PAT})\.?\s+(20\d{{2}})\b)",
        r"\1 \3 - \2",
        norm_text,
    )
    # İngilizce Ay Gün - Ay Gün, Yıl: "september 2 - december 1, 2026"
    s = re.sub(
        rf"(\b(?:{MONTH_PAT})\.?\s+\d{{1,2}})\s*(?:[-–—]|to|until|through)\s*((?:{MONTH_PAT})\.?\s+\d{{1,2}},?\s+(20\d{{2}})\b)",
        r"\1, \3 - \2",
        s,
    )
    # Aynı ay aralığı: "22-24 ekim 2026"
    s = re.sub(
        rf"(\b\d{{1,2}})\s*[-–—]\s*(\d{{1,2}}\s+({MONTH_PAT})\.?\s+(20\d{{2}})\b)",
        r"\1 \3 \4 - \2",
        s,
    )
    return s


def parse_tr_dates(text):
    """ISO, GG.AA.YYYY, '14 ARALIK 2026', '15 May 2026', 'May 15, 2026' ve ortak yıllı aralıkları YYYY-AA-GG listesi döner."""
    found = set()
    norm = expand_shared_year_ranges(normalize_text(text))

    # ISO YYYY-AA-GG
    for y, m, d in re.findall(r"\b(20\d{2})-(\d{2})-(\d{2})\b", norm):
        try:
            found.add(datetime(int(y), int(m), int(d)).strftime("%Y-%m-%d"))
        except ValueError:
            continue

    # GG.AA.YYYY veya GG/AA/YYYY
    for d, m, y in re.findall(r"\b(\d{1,2})[./](\d{1,2})[./](20\d{2})\b", norm):
        try:
            found.add(datetime(int(y), int(m), int(d)).strftime("%Y-%m-%d"))
        except ValueError:
            continue

    # "14 aralik 2026" veya "17 sep 2026"
    for d, m_name, y in re.findall(rf"\b(\d{{1,2}})\s+({MONTH_PAT})\.?\s+(20\d{{2}})\b", norm):
        try:
            found.add(datetime(int(y), int(MONTHS_MAP[m_name]), int(d)).strftime("%Y-%m-%d"))
        except ValueError:
            continue

    # "may 15, 2026"
    for m_name, d, y in re.findall(rf"\b({MONTH_PAT})\.?\s+(\d{{1,2}}),?\s+(20\d{{2}})\b", norm):
        try:
            found.add(datetime(int(y), int(MONTHS_MAP[m_name]), int(d)).strftime("%Y-%m-%d"))
        except ValueError:
            continue

    return sorted(found)


def _has_non_deadline_context(norm_text, start_idx, end_idx):
    left_bound = max(0, start_idx - 50)
    right_bound = min(len(norm_text), end_idx + 50)
    left_part = norm_text[left_bound:start_idx]
    right_part = norm_text[end_idx:right_bound]
    # Önceki/sonraki cümleye taşma (". " veya "; " veya "! " sınırı)
    left_sent = re.split(r"[.;!?]\s+", left_part)[-1]
    right_sent = re.split(r"[.;!?]\s+", right_part)[0]
    window = f"{left_sent} {norm_text[start_idx:end_idx]} {right_sent}"
    return any(k in window for k in NON_DEADLINE_CONTEXT_KEYWORDS)


def extract_call_dates(text, target_years, today_str, pub_date=None, archived_start=None):
    """
    Açık tarih aralıkları, etiketli son başvuru tarihleri ve esnek ifadelerle (başlangıç, bitiş, durum) döndürür.
    status değerleri: "ok", "pending_unlabeled", "pending_suspicious_year", "no_dates"
    """
    norm = expand_shared_year_ranges(normalize_text(text))
    all_dates = [d for d in parse_tr_dates(text) if d[:4] in target_years]
    if not all_dates:
        return None, None, "no_dates", []

    date_pat = (
        rf"(?:\b20\d{{2}}-\d{{2}}-\d{{2}}\b"
        rf"|\b\d{{1,2}}[./]\d{{1,2}}[./]20\d{{2}}\b"
        rf"|\b\d{{1,2}}\s+(?:{MONTH_PAT})\.?\s+20\d{{2}}\b"
        rf"|\b(?:{MONTH_PAT})\.?\s+\d{{1,2}},?\s+20\d{{2}}\b)"
    )

    explicit_start = None
    explicit_end = None
    end_confidence = None

    # 1. Açık başvuru aralığı kalıpları ("from X until Y", "X - Y tarihleri arasinda", "X ile Y arasinda")
    range_patterns = [
        rf"(?:from|between)\s+({date_pat})\s*(?:to|until|through|and|[-–—])\s*({date_pat})",
        rf"({date_pat})\s*[-–—]\s*({date_pat})\s*(?:tarihleri\s+arasinda)",
        rf"({date_pat})\s+(?:ile)\s+({date_pat})\s+(?:arasinda)",
    ]
    for pat in range_patterns:
        for m in re.finditer(pat, norm):
            if _has_non_deadline_context(norm, m.start(), m.end()):
                continue
            d1_list = [d for d in parse_tr_dates(m.group(1)) if d in all_dates]
            d2_list = [d for d in parse_tr_dates(m.group(2)) if d in all_dates]
            if d1_list and d2_list and d1_list[0] <= d2_list[0]:
                explicit_start = d1_list[0]
                explicit_end = d2_list[0]
                end_confidence = "range"
                break
        if explicit_end:
            break

    # 2. Açık başlangıç etiketi (henüz aralıktan bulunmadıysa)
    if not explicit_start:
        start_patterns = [
            rf"(?:basvuru\s+baslangic(?:\s+tarihi)?|baslangic\s+tarihi|start\s+of\s+the\s+call|opening\s+date|applications?\s+open(?:\s+on)?|opens\s+on)\s*[:\-–]?\s*({date_pat})",
            rf"({date_pat})\s*(?:\([^)]{{1,25}}\)|[\-–:,\s]{{0,25}})(?:basvuru\s+baslangic|opening\s+date|start\s+of\s+the\s+call)",
        ]
        for pat in start_patterns:
            m = re.search(pat, norm)
            if m:
                cand = [d for d in parse_tr_dates(m.group(1)) if d in all_dates]
                if cand:
                    explicit_start = cand[0]
                    break

    # 3. Güçlü bitiş etiketi (tarihten sonra veya önce; "(17:00 CET)" / "- 23.59" gibi saat eklerine izin verir)
    time_gap = r"(?:\([^)]{1,25}\)|[\-–:,\s]|[0-2]?\d[:.][0-5]\d|\b(?:cet|cest|utc|tsi|trt|gmt|saat|saatinde)\b){0,30}"
    strong_end_patterns = [
        # Tarih -> Etiket (örn. "1 december 2026 (17:00 cet) deadline for applications")
        rf"({date_pat})\s*{time_gap}(?:closing\s+of\s+the\s+call|closing\s+date|deadline\s+for\s+applications?|application\s+deadline|submission\s+deadline|nomination\s+deadline|deadline|son\s+basvuru(?:\s+tarihi)?|basvuru\s+bitis(?:\s+tarihi)?)",
        # Etiket -> Tarih (örn. "son basvuru: 22 ocak 2027")
        rf"(?:son\s+basvuru(?:\s+tarihi)?|basvuru\s+bitis(?:\s+tarihi)?|basvuru\s+kapanis(?:\s+tarihi)?|application\s+deadline|deadline\s+for\s+applications?|submission\s+deadline|nomination\s+deadline|closing\s+date|closing\s+of\s+the\s+call|closes\s+on|deadline|son\s+tarih)\s*[:\-–]?\s*({date_pat})",
    ]
    for pat in strong_end_patterns:
        for m in re.finditer(pat, norm):
            cand = [d for d in parse_tr_dates(m.group(1)) if d in all_dates]
            if cand:
                explicit_end = cand[0]
                end_confidence = "strong"
                break
        if end_confidence == "strong":
            break

    # 4. Esnek bitiş ifadeleri ("... tarihine kadar", "en gec ...", "until ...", "by ...")
    if not explicit_end:
        flexible_end_patterns = [
            rf"({date_pat})\s*(?:tarihine\s+kadar|tarihine\s+dek|gunune\s+kadar|tarihinde\s+sona\s+erecek|tarihinde\s+sona\s+erer|tarihinde\s+sona\s+ermistir|tarihinde\s+sonlanmistir|tarihinde\s+kapanmistir)",
            rf"(?:en\s+gec)\s*({date_pat})",
            rf"(?:no\s+later\s+than|until|before|by|closed\s+on)\s+({date_pat})",
        ]
        flex_candidates = []
        for pat in flexible_end_patterns:
            for m in re.finditer(pat, norm):
                if _has_non_deadline_context(norm, m.start(), m.end()):
                    continue
                cand = [d for d in parse_tr_dates(m.group(1)) if d in all_dates]
                if cand:
                    flex_candidates.append(cand[0])
        if flex_candidates:
            explicit_end = max(flex_candidates)
            end_confidence = "flexible"

    # Etiketli veya esnek bir bitiş bulunamadıysa tahmin etme -> manuel inceleme listesine al
    if not explicit_end:
        return None, None, "pending_unlabeled", all_dates

    # Sayfada başvurunun kapandığı açıkça yazılıysa ve seçilen tarih gelecekteyse geçmişe çek
    if explicit_end >= today_str and any(p in norm for p in CLOSED_PHRASES):
        past_dates = [d for d in all_dates if d < today_str]
        if past_dates:
            explicit_end = past_dates[-1]
        else:
            return None, None, "pending_unlabeled", all_dates

    # Yayın tarihinden 180 günden fazla önce görünen bitiş tarihi olası yıl yazım hatasıdır (örn. BAGEP 2026 vs 2027)
    if pub_date and explicit_end < pub_date:
        try:
            gap_days = (datetime.strptime(pub_date, "%Y-%m-%d") - datetime.strptime(explicit_end, "%Y-%m-%d")).days
            if gap_days > 180:
                return explicit_start or pub_date, explicit_end, "pending_suspicious_year", all_dates
        except ValueError:
            pass

    # Başlangıç tarihi önceliği: açık başlangıç -> yayın tarihi -> arşivdeki ilk görme tarihi -> bugün
    if explicit_start and explicit_start <= explicit_end:
        start_date = explicit_start
    elif pub_date and pub_date <= explicit_end:
        start_date = pub_date
    elif archived_start and archived_start <= explicit_end:
        start_date = archived_start
    else:
        start_date = today_str if today_str <= explicit_end else explicit_end

    return start_date, explicit_end, "ok", all_dates


def extract_dates_from_pdf(pdf_url):
    try:
        resp = requests.get(pdf_url, headers=HEADERS, timeout=25, verify=False)
        resp.raise_for_status()
        reader = PdfReader(BytesIO(resp.content))
        text = " ".join((page.extract_text() or "") for page in reader.pages[:2])
        return text
    except Exception as e:
        print(f"PDF okuma hatası ({pdf_url}): {e}")
        return ""


def fetch_url_with_retry(url, timeout=30):
    for attempt in range(2):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=timeout, verify=False)
            resp.raise_for_status()
            return resp
        except Exception as e:
            if attempt == 0:
                time.sleep(2)
            else:
                print(f"Bağlantı hatası ({url}): {e}")
    return None


def _make_pending_entry(item_id, kurum, baslik, url, found_dates, reason):
    return {
        "id": item_id,
        "kurum": kurum,
        "baslik": baslik,
        "url": url,
        "bulunan_tarihler": found_dates[:8],
        "sebep": reason,
        "tespit_tarihi": utc_today_str(),
        "taslak": {
            "id": item_id,
            "kurum": kurum,
            "baslik": baslik,
            "program_adi": baslik,
            "surekli_acik": False,
            "baslangic": "YYYY-AA-GG",
            "bitis": "YYYY-AA-GG",
            "url": url,
        },
    }


def _evaluate_page(
    kurum,
    baslik,
    program_adi,
    url,
    item_id,
    body_text,
    pub_date,
    target_years,
    today_str,
    archived_starts,
    pending_list,
    exclude_keywords=None,
):
    if not is_valid_application_page(f"{baslik} {program_adi}", url, body_text, exclude_keywords):
        return None

    archived_start = archived_starts.get(item_id) or archived_starts.get(normalize_url_key(url))
    start_date, end_date, status, found_dates = extract_call_dates(
        body_text, target_years, today_str, pub_date=pub_date, archived_start=archived_start
    )

    if status == "ok":
        return {
            "id": item_id,
            "kurum": kurum,
            "baslik": baslik,
            "program_adi": program_adi,
            "surekli_acik": False,
            "baslangic": start_date,
            "bitis": end_date,
            "url": url,
        }

    if status in ("pending_unlabeled", "pending_suspicious_year"):
        reason = (
            "Açık son başvuru etiketi, aralığı veya esnek bitiş ifadesi bulunamadı."
            if status == "pending_unlabeled"
            else f"Bitiş tarihi ({end_date}) yayın tarihinden ({pub_date}) çok önce; olası yıl yazım hatası."
        )
        pending_list.append(_make_pending_entry(item_id, kurum, baslik, url, found_dates, reason))

    return None


def fetch_award_source(source, archived_starts, pending_list):
    """Ana sayfayı ve varsa güncel/gelecek yıl ödül alt linklerini tarayıp ödül çağrılarını çıkarır."""
    kurum = source["kurum"]
    ad = source["ad"]
    page_url = source["url"]
    exclude_keywords = source.get("exclude_keywords")
    prefer_self = source.get("prefer_self", False)

    if is_non_call_link(ad, page_url):
        print(f"{ad}: Tören/haber/ilan filtresiyle baştan elendi.")
        return []

    current_year = datetime.now(timezone.utc).year
    target_years = [str(current_year), str(current_year + 1)]
    today_str = utc_today_str()
    results = []

    resp = fetch_url_with_retry(page_url)
    if resp is None:
        return []

    raw_soup = BeautifulSoup(resp.text, "html.parser")
    soup = clean_soup(BeautifulSoup(resp.text, "html.parser"))

    h1_tag = soup.find("h1")
    h1_text = h1_tag.get_text(" ", strip=True) if h1_tag else ""

    if h1_text and is_non_call_link(h1_text, page_url):
        print(f"{ad} ({h1_text}): Tören/kazanan/etkinlik duyurusu (elendi).")
        return []

    generic_texts = ("to know more", "detayli bilgi", "tiklay", "read more", "more info")
    if h1_text and len(h1_text) > 5 and any(g in normalize_text(ad) for g in generic_texts):
        ad = f"{ad.split(' - ')[0]} - {h1_text[:55]}"

    main_text = get_content_text(soup)
    pub_date = extract_publication_date(raw_soup, soup, today_str)

    if exclude_keywords and any(normalize_text(k) in normalize_text(main_text) for k in exclude_keywords):
        print(f"{ad}: Hariç tutma filtresiyle elendi.")
        return []

    def try_self():
        slug = re.sub(r"[^a-zA-Z0-9]+", "-", ad.lower())[:35]
        item_id = f"odul-{kurum.lower()}-{slug}"
        rec = _evaluate_page(
            kurum, ad, ad, page_url, item_id, main_text, pub_date,
            target_years, today_str, archived_starts, pending_list, exclude_keywords
        )
        if rec:
            results.append(rec)

    # prefer_self=True olan tekil ödül sayfalarında önce kendi gövdesini oku
    if prefer_self:
        try_self()
        if results:
            print(f"{ad}: 1 kayıt bulundu (doğrudan sayfa).")
            return results

    page_domain = urlparse(page_url).netloc

    # Alt link keşfi: yalnızca güncel/gelecek yıl + ödül/çağrı sinyali taşıyan aynı alan adı linkleri
    yearly_links = []
    seen_urls = set()
    for a in soup.find_all("a", href=True):
        text = " ".join(a.get_text(" ", strip=True).split())
        href = a["href"]
        full_url = urljoin(page_url, href).split("#")[0]

        if urlparse(full_url).netloc != page_domain:
            continue
        if is_non_call_link(text, full_url):
            continue

        combined = normalize_text(f"{text} {href}")
        has_year = any(y in combined for y in target_years)
        has_signal = any(s in combined for s in AWARD_LINK_SIGNAL_KEYWORDS)
        if has_year and has_signal:
            if full_url not in seen_urls and full_url.rstrip("/") != page_url.rstrip("/"):
                seen_urls.add(full_url)
                yearly_links.append((text or ad, full_url))

    # Alt linkleri tara
    for link_text, detail_url in yearly_links[:4]:
        if detail_url.lower().endswith(".pdf"):
            d_text = extract_dates_from_pdf(detail_url)
            d_h1 = ""
            d_pub = None
        else:
            d_resp = fetch_url_with_retry(detail_url, timeout=20)
            if not d_resp:
                continue
            d_raw = BeautifulSoup(d_resp.text, "html.parser")
            d_soup = clean_soup(BeautifulSoup(d_resp.text, "html.parser"))
            d_h1 = d_soup.find("h1").get_text(" ", strip=True) if d_soup.find("h1") else ""
            d_text = get_content_text(d_soup)
            d_pub = extract_publication_date(d_raw, d_soup, today_str)

        slug = re.sub(r"[^a-zA-Z0-9]+", "-", detail_url.strip("/"))[-30:]
        item_id = f"odul-{kurum.lower()}-{slug}"
        baslik = ad if len(link_text) < 8 else f"{ad} ({link_text[:30]})"
        program_adi = f"{ad} - {link_text}"

        # H1 daha açıklayıcı ve temizse kontrol için birleştir
        if not is_valid_application_page(f"{link_text} {d_h1}", detail_url, d_text, exclude_keywords):
            continue

        rec = _evaluate_page(
            kurum, baslik, program_adi, detail_url, item_id, d_text, d_pub,
            target_years, today_str, archived_starts, pending_list, exclude_keywords
        )
        if rec:
            results.append(rec)

    # Alt linkten kayıt çıkmadıysa (ve prefer_self henüz denenmediyse) ana sayfayı kontrol et
    if not results and not prefer_self:
        try_self()

    print(f"{ad}: {len(results)} kayıt bulundu.")
    return results


def fetch_hub_awards(source, archived_starts, pending_list):
    """Ana ödül sayfasını ve altındaki ödül/program linklerini tarar."""
    hub_url = source["url"].rstrip("/")
    kurum = source["kurum"]
    results = []

    resp = fetch_url_with_retry(hub_url)
    if resp is None:
        return []

    soup = clean_soup(BeautifulSoup(resp.text, "html.parser"))

    if hub_url.lower().endswith((".htm", ".html")):
        base_prefix = hub_url.rsplit("/", 1)[0] + "/"
    else:
        base_prefix = hub_url + "/"

    allow_domain = source.get("allow_domain", False)
    hub_domain = urlparse(hub_url).netloc
    keywords = [normalize_text(k) for k in (source.get("keywords") or [])]
    sub_pages = []
    seen = {hub_url}

    for a in soup.find_all("a", href=True):
        text = " ".join(a.get_text(" ", strip=True).split())
        full_url = urljoin(base_prefix, a["href"]).split("#")[0].rstrip("/")

        if is_non_call_link(text, full_url):
            continue

        if keywords and not any(k in normalize_text(f"{text} {full_url}") for k in keywords):
            continue

        valid_path = (urlparse(full_url).netloc == hub_domain) if allow_domain else full_url.startswith(base_prefix)
        if valid_path and full_url not in seen and len(text) >= 4:
            seen.add(full_url)
            sub_pages.append({
                "kurum": kurum,
                "ad": f"{source['ad']} - {text[:25]}",
                "url": full_url,
                "exclude_keywords": source.get("exclude_keywords"),
            })

    print(f"{source['ad']} (Merkez): {len(sub_pages)} alt sayfa keşfedildi.")

    for sub in sub_pages[:20]:
        results.extend(fetch_award_source(sub, archived_starts, pending_list))

    if not results:
        results.extend(fetch_award_source(source, archived_starts, pending_list))

    return results


def fetch_tubitak_odul_portal():
    """oduller.tubitak.gov.tr portalındaki aktif ödül tablosunu okur."""
    portal_url = "https://oduller.tubitak.gov.tr/odulBasvurulari/odulBasvurulari.htm"
    today_str = utc_today_str()
    results = []

    resp = fetch_url_with_retry(portal_url)
    if resp is None:
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    panel = soup.find("div", class_="index-portal-panel-body-table")
    if not panel:
        print("TÜBİTAK Ödül Portalı: Tablo alanı bulunamadı.")
        return []

    rows = panel.find_all("tr", attrs={"data-program-cagri-id": True})
    if rows:
        for row in rows:
            cagri_id = row.get("data-program-cagri-id", "").strip()
            program_adi = row.get("data-program-adi", "").strip()
            cagri_adi = row.get("data-cagri-adi", "").strip()
            baslangic = parse_tr_dates(row.get("data-baslangic", ""))
            bitis = parse_tr_dates(row.get("data-bitis", ""))
            detay_url = row.get("data-bilgi-notu-url", "").strip() or portal_url

            if not bitis:
                continue

            results.append({
                "id": f"odul-tubitak-portal-{cagri_id}",
                "kurum": "TÜBİTAK",
                "baslik": cagri_adi if cagri_adi and cagri_adi != "-" else program_adi,
                "program_adi": program_adi,
                "surekli_acik": False,
                "baslangic": baslangic[0] if baslangic else today_str,
                "bitis": bitis[-1],
                "url": detay_url,
            })
    else:
        for idx, tr in enumerate(panel.select("table tbody tr")):
            cols = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            row_text = " ".join(cols)
            dates = parse_tr_dates(row_text)
            if not dates or not cols:
                continue

            end_date = dates[-1]
            start_date = dates[0] if len(dates) >= 2 else (today_str if today_str < end_date else end_date)
            title = cols[0] if len(cols[0]) > 5 else row_text[:60]

            results.append({
                "id": f"odul-tubitak-portal-row-{idx}",
                "kurum": "TÜBİTAK",
                "baslik": title,
                "program_adi": title,
                "surekli_acik": False,
                "baslangic": start_date,
                "bitis": end_date,
                "url": portal_url,
            })

    print(f"TÜBİTAK Ödül Portalı: {len(results)} aktif çağrı bulundu.")
    return results


def fetch_tuseb_awards():
    """TÜSEB TBYS API'sinden adında 'ödül' veya 'Aziz Sancar' geçen aktif/geçmiş ödül çağrılarını çeker."""
    endpoints = [
        "https://tbysbff.tuseb.gov.tr/api/Cagri/AktifCagrilar",
        "https://tbysbff.tuseb.gov.tr/api/Cagri/GecmisCagrilar",
    ]
    portal_url = "https://tbys.tuseb.gov.tr/"
    today_str = utc_today_str()
    results = []
    seen_ids = set()

    headers = {
        **HEADERS,
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Origin": "https://tbys.tuseb.gov.tr",
        "Referer": "https://tbys.tuseb.gov.tr/",
    }

    for api_url in endpoints:
        try:
            resp = requests.post(api_url, headers=headers, json={}, timeout=25, verify=False)
            resp.raise_for_status()
            items = (resp.json().get("value") or {}).get("data") or []

            for item in items:
                kodu = (item.get("kodu") or "").strip()
                konu = (item.get("konu") or "").strip()
                combined = normalize_text(f"{kodu} {konu}")

                if not any(k in combined for k in ("odul", "aziz sancar")):
                    continue

                uid = f"odul-tuseb-{item.get('id') or kodu}"
                if uid in seen_ids:
                    continue

                start_date = (item.get("baslangicTarihi") or "")[:10]
                end_date = (item.get("bitisTarihi") or "")[:10]
                if not end_date or end_date < "2025-01-01":
                    continue

                seen_ids.add(uid)
                results.append({
                    "id": uid,
                    "kurum": "TÜSEB",
                    "baslik": kodu if kodu else (konu[:60] + ("..." if len(konu) > 60 else "")),
                    "program_adi": konu,
                    "surekli_acik": False,
                    "baslangic": start_date or today_str,
                    "bitis": end_date,
                    "url": portal_url,
                })
        except Exception as e:
            print(f"TÜSEB Ödül API hatası ({api_url}): {e}")

    print(f"TÜSEB Ödülleri (TBYS): {len(results)} kayıt bulundu.")
    return results


def fetch_ams_awards():
    url = "https://www.ams.org/prizes-awards/palist.cgi?deadline=yes&sort=keyword-asc"
    resp = fetch_url_with_retry(url, timeout=15)
    if not resp:
        print("AMS Matematik Ödülleri: Sayfa çekilemedi.")
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    today = datetime.now(timezone.utc)
    today_str = today.strftime("%Y-%m-%d")
    target_years = {str(today.year), str(today.year + 1)}

    exclude_keywords = [
        "u.s. citizen",
        "us citizen",
        "citizens of the united states",
        "united states citizen",
        "u.s. resident",
        "residents of the united states",
        "permanent resident",
        "studying in the u.s.",
        "institutions in the united states",
        "u.s. institution",
        "north american institution",
        "visas that allow",
    ]

    results = []
    seen = set()

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if "paview.cgi" not in href:
            continue

        title = a.get_text(" ", strip=True)
        title_lower = title.lower()
        if not title or len(title) < 4 or "archive" in title_lower:
            continue

        if any(k in title_lower for k in AMS_EXCLUDE_TITLE_KEYWORDS):
            continue

        full_url = urljoin(url, href).split("#")[0]
        if full_url in seen:
            continue

        container = a.find_parent(["li", "tr", "p", "div"])
        block_text = container.get_text(" ", strip=True) if container else title
        if len(block_text) <= len(title) + 10 and container and container.parent:
            block_text = container.parent.get_text(" ", strip=True)

        if any(k in block_text.lower() for k in exclude_keywords):
            continue

        dates = [d for d in parse_tr_dates(block_text) if d[:4] in target_years]
        if not dates:
            continue

        detail_resp = fetch_url_with_retry(full_url, timeout=15)
        if detail_resp:
            detail_soup = clean_soup(BeautifulSoup(detail_resp.text, "html.parser"))
            detail_text = detail_soup.get_text(" ", strip=True).lower()
            if any(k in detail_text for k in exclude_keywords):
                print(f"AMS (elendi - ABD kısıtı): {title}")
                continue

        seen.add(full_url)
        end_date = dates[-1]
        start_date = dates[0] if len(dates) >= 2 else (today_str if today_str < end_date else end_date)
        slug = re.sub(r"[^a-zA-Z0-9]+", "-", title.lower()).strip("-")[:35]

        results.append({
            "id": f"odul-ams-{slug}",
            "kurum": "AMS",
            "baslik": f"AMS - {title}",
            "program_adi": title,
            "surekli_acik": False,
            "baslangic": start_date,
            "bitis": end_date,
            "url": full_url,
        })

    print(f"AMS Matematik Ödülleri: {len(results)} ayrı ödül çekildi.")
    return results


def load_manual_awards():
    if not os.path.exists(MANUAL_FILE):
        return []
    try:
        with open(MANUAL_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception as e:
        print(f"Manuel ödül okuma hatası: {e}")
        return []


def load_archived_awards():
    """Mevcut oduller.json içindeki 2025 sonrası kayıtları arşiv/yedek olarak korur."""
    if not os.path.exists(OUTPUT_FILE):
        return []
    try:
        with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
            existing = json.load(f)
        return [a for a in existing if (a.get("bitis") or "") >= "2025-01-01"]
    except Exception:
        return []


def main():
    today_str = utc_today_str()
    archived = load_archived_awards()

    # İlk görme (başlangıç) tarihlerini id ve URL bazında sakla
    archived_starts = {}
    for a in archived:
        if a.get("baslangic"):
            if a.get("id"):
                archived_starts[a["id"]] = a["baslangic"]
            if a.get("url"):
                archived_starts[normalize_url_key(a["url"])] = a["baslangic"]

    pending_list = []

    ams_fetched = fetch_ams_awards()
    fetched = fetch_tubitak_odul_portal() + fetch_tuseb_awards() + ams_fetched
    for source in AWARD_SOURCES:
        if source.get("hub"):
            fetched.extend(fetch_hub_awards(source, archived_starts, pending_list))
        else:
            fetched.extend(fetch_award_source(source, archived_starts, pending_list))

    # AMS başarıyla çekildiyse aktif eski AMS kayıtlarını arşivden temizle
    if ams_fetched:
        archived = [
            a for a in archived
            if not (a.get("kurum") == "AMS" and (a.get("bitis") or "") >= today_str)
        ]

    manual = load_manual_awards()
    manual_ids = {m.get("id") for m in manual if m.get("id")}
    manual_urls = {normalize_url_key(m.get("url")) for m in manual if m.get("url")}

    shared_portals = {
        "https://tbys.tuseb.gov.tr",
        "https://oduller.tubitak.gov.tr/odulbasvurulari/odulbasvurulari.htm",
    }

    # Öncelik sırası: Manuel > Güncel > Arşiv (hem ID hem URL bazında manuel baskın çıkar)
    final_list = []
    seen_ids = set()
    seen_urls = set()

    def try_add(item, is_manual=False):
        item_id = item.get("id")
        if not item_id or item_id in seen_ids:
            return

        if not is_manual:
            combined_norm = normalize_text(
                f"{item.get('baslik', '')} {item.get('program_adi', '')} {item.get('url', '')}"
            )
            if item.get("kurum") == "AMS" and any(k in combined_norm for k in AMS_EXCLUDE_TITLE_KEYWORDS):
                return
            if any(k in combined_norm for k in NON_CALL_URL_TITLE_KEYWORDS):
                return

        norm_url = normalize_url_key(item.get("url"))
        if norm_url and norm_url not in shared_portals:
            if norm_url in seen_urls:
                return
            seen_urls.add(norm_url)

        for field in ("baslik", "program_adi"):
            if item.get(field):
                item[field] = re.sub(r"\s*\.(pdf|docx?|xlsx?)$", "", item[field], flags=re.IGNORECASE).strip()

        seen_ids.add(item_id)
        final_list.append(item)

    for item in manual:
        try_add(item, is_manual=True)
    for item in fetched:
        try_add(item, is_manual=False)
    for item in archived:
        try_add(item, is_manual=False)

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(final_list, f, ensure_ascii=False, indent=2)

    # Kontrol gerektiren sayfalar: zaten oduller.json veya manuel_oduller.json içinde olanları çıkar
    final_urls = {normalize_url_key(x.get("url")) for x in final_list if x.get("url")}
    final_ids = {x.get("id") for x in final_list if x.get("id")}
    dedup_pending = []
    seen_pending_urls = set()
    for p in pending_list:
        p_url = normalize_url_key(p.get("url"))
        p_id = p.get("id")
        if not p_url or p_url in seen_pending_urls:
            continue
        if p_url in final_urls or p_url in manual_urls or p_id in final_ids or p_id in manual_ids:
            continue
        seen_pending_urls.add(p_url)
        dedup_pending.append(p)

    with open(PENDING_FILE, "w", encoding="utf-8") as f:
        json.dump(dedup_pending, f, ensure_ascii=False, indent=2)

    print(f"Toplam {len(final_list)} akademik ödül {OUTPUT_FILE} dosyasına kaydedildi.")
    print(f"Kontrol bekleyen {len(dedup_pending)} aday sayfa {PENDING_FILE} dosyasına yazıldı.")


if __name__ == "__main__":
    main()
