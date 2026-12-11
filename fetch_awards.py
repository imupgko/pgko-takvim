from io import BytesIO
from pypdf import PdfReader
import time
import json
import os
import re
from datetime import datetime
from urllib.parse import urljoin, urlparse
import requests
import urllib3
from bs4 import BeautifulSoup

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

OUTPUT_FILE = "oduller.json"
MANUAL_FILE = "manuel_oduller.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

MONTHS_MAP = {
    "ocak": "01", "şubat": "02", "mart": "03", "nisan": "04",
    "mayıs": "05", "haziran": "06", "temmuz": "07", "ağustos": "08",
    "eylül": "09", "ekim": "10", "kasım": "11", "aralık": "12",
    "january": "01", "february": "02", "march": "03", "april": "04",
    "may": "05", "june": "06", "july": "07", "august": "08",
    "september": "09", "october": "10", "november": "11", "december": "12",
}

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

AMS_EXCLUDE_TITLE_KEYWORDS = (
    "fellowship",
    "internship",
    "scholarship",
    "travel grant",
    "mass media",
    "congressional",
    "summer program",
)

# Takip edilecek tüm akademik ödül kaynakları (daraltılmış güvenli anahtar kelimelerle)
AWARD_SOURCES = [
    # TÜBA
    {"kurum": "TÜBA", "ad": "TÜBA Ödülleri", "url": "https://www.tuba.gov.tr/tr/tuba-odulleri", "hub": True},
    # TÜBİTAK
    {"kurum": "TÜBİTAK", "ad": "TÜBİTAK Kurumsal Ödüller", "url": "https://tubitak.gov.tr/tr/kurumsal/oduller", "hub": True},
    {"kurum": "TÜBİTAK", "ad": "TÜBİTAK Bilim ve Toplum Ödülleri", "url": "https://tubitak.gov.tr/tr/destekler/bilim-toplum", "hub": True, "keywords": ["odul"]},
    # YÖK
    {"kurum": "YÖK", "ad": "YÖK Üstün Başarı Ödülleri", "url": "https://proje.yok.gov.tr/tr/page/621"},
    # BAGEP
    {"kurum": "BAGEP", "ad": "Bilim Akademisi BAGEP Ödülleri", "url": "https://bilimakademisi.org/bagep/"},

    # Diğer Vakıf ve Kurum Ödülleri
    {"kurum": "Diğer", "ad": "L'Oréal-UNESCO Türkiye Ulusal Programı", "url": "https://www.forwomeninscience.com/authority/turkey---national-program", "hub": True, "keywords": ["discover", "know more", "challenge", "apply"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "L'Oréal-UNESCO Uluslararası Ödülleri", "url": "https://www.forwomeninscience.com/authority/international-awards", "hub": True, "keywords": ["discover", "know more", "challenge", "apply"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "ODTÜ Parlar Vakfı Ödülleri", "url": "https://parlar.org.tr/sayfa-odul-basvurulari-10"},
    {"kurum": "Diğer", "ad": "ODTÜ Parlar Duyurular", "url": "https://parlar.org.tr/duyurular", "hub": True, "keywords": ["odul"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "Rahmi M. Koç Bilim Madalyası", "url": "https://bilimmadalyasi.ku.edu.tr/", "hub": True, "keywords": ["basvuru", "aday", "nomination", "apply", "takvim", "calendar"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "İlim Yayma Ödülleri", "url": "https://www.ilimyaymaodulleri.org/", "hub": True, "keywords": ["basvuru", "takvim", "duyuru"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "Elginkan Vakfı Ödülleri", "url": "https://www.elginkanvakfi.org.tr/", "hub": True, "keywords": ["odul"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "TGC Sedat Simavi Ödülleri", "url": "https://www.tgc.org.tr/oduller/sedat-simavi-odulleri.html", "hub": True, "keywords": ["simavi"], "allow_domain": True},
    {
        "kurum": "Diğer",
        "ad": "EIC & EIT European Prize for Women Innovators",
        "url": "https://eic.ec.europa.eu/eic-prizes/european-prize-women-innovators-powered-eic-eit_en",
        "hub": True,
        "keywords": ["women-innovators"],
        "exclude_keywords": [
            "call for expressions of interest",
            "citizens of one of the member states",
        ],
        "allow_domain": True,
    },
    {"kurum": "Diğer", "ad": "TÜRKPATENT ISIF Uluslararası Buluş Ödülleri", "url": "https://isif.turkpatent.gov.tr/", "hub": True, "keywords": ["apply", "basvuru"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "IEEE Türkiye Bilim Ödülleri", "url": "https://www.ieee.org.tr/ieee-turkiye-bilim-odulleri/", "hub": True, "keywords": ["odul"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "IEEE Türkiye Duyurular", "url": "https://www.ieee.org.tr/", "hub": True, "keywords": ["odul"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "Kadir Has Ödülleri", "url": "https://www.khas.edu.tr/kadir-has-odulleri/", "hub": True, "keywords": ["odul"], "allow_domain": True},
    {"kurum": "Diğer", "ad": "Kadir Has Ödülleri Portalı", "url": "https://odul.khas.edu.tr/"},
]


def normalize_text(text):
    """Türkçe/İngilizce büyük-küçük harf ve aksan farklarını kaldırarak karşılaştırma metni üretir."""
    s = (text or "").replace("İ", "i").replace("I", "i").lower().replace("\u0307", "")
    return s.translate(str.maketrans("çğıöşü", "cgiosu"))


def is_non_call_link(text, url=""):
    combined = normalize_text(f"{text} {url}")
    return any(k in combined for k in NON_CALL_URL_TITLE_KEYWORDS)


def is_valid_application_page(title, url, body_text, exclude_keywords=None):
    """Sayfanın tören/kazanan duyurusu veya hariç tutulan ilan değil, gerçek bir başvuru sayfası olduğunu doğrular."""
    if is_non_call_link(title, url):
        return False

    norm_body = normalize_text(body_text)

    if exclude_keywords and any(normalize_text(k) in norm_body for k in exclude_keywords):
        return False

    # Giriş metninde açıkça tören/kazanan ilanı geçiyorsa ele
    opening = norm_body[:600]
    if any(k in opening for k in NON_CALL_BODY_OPENING_KEYWORDS):
        return False

    # Sayfada başvuru/adaylık ile ilgili en az bir ifade bulunmalı
    if not any(k in norm_body for k in APPLICATION_KEYWORDS):
        return False

    return True


def clean_soup(soup):
    for tag in soup.find_all(["header", "nav", "footer", "aside", "script", "style"]):
        tag.decompose()
    return soup


def parse_tr_dates(text):
    """GG.AA.YYYY, '15 Mayıs 2026', '15 May 2026' ve 'May 15, 2026' tarihlerini YYYY-AA-GG listesi döner."""
    found = set()

    for d, m, y in re.findall(r"\b(\d{1,2})[./](\d{1,2})[./](20\d{2})\b", text):
        try:
            found.add(datetime(int(y), int(m), int(d)).strftime("%Y-%m-%d"))
        except ValueError:
            continue

    lower_text = text.replace("İ", "i").lower().replace("\u0307", "")
    month_pattern = "|".join(MONTHS_MAP.keys())

    # "15 Mayıs 2026" veya "15 May 2026"
    for d, m_name, y in re.findall(rf"\b(\d{{1,2}})\s+({month_pattern})\s+(20\d{{2}})\b", lower_text):
        try:
            found.add(datetime(int(y), int(MONTHS_MAP[m_name]), int(d)).strftime("%Y-%m-%d"))
        except ValueError:
            continue

    # "May 15, 2026"
    for m_name, d, y in re.findall(rf"\b({month_pattern})\s+(\d{{1,2}}),?\s+(20\d{{2}})\b", lower_text):
        try:
            found.add(datetime(int(y), int(MONTHS_MAP[m_name]), int(d)).strftime("%Y-%m-%d"))
        except ValueError:
            continue

    return sorted(found)


def extract_deadline_from_text(text, fallback_dates):
    """Metinde açıkça 'son başvuru / deadline / closing' etiketiyle verilen tarihi tören veya jüri tarihinden ayırır."""
    clean_text = text.replace("İ", "i").lower().replace("\u0307", "")
    month_pat = "|".join(MONTHS_MAP.keys())
    date_pat = (
        rf"(?:\b\d{{1,2}}[./]\d{{1,2}}[./]20\d{{2}}\b"
        rf"|\b\d{{1,2}}\s+(?:{month_pat})\s+20\d{{2}}\b"
        rf"|\b(?:{month_pat})\s+\d{{1,2}},?\s+20\d{{2}}\b)"
    )

    patterns = [
        # 1. Önce etiketin hemen ÖNÜNDEKİ tarihe bak (örn. "July 5, 2026 Closing of the call")
        rf"({date_pat})\s*[\-–:,\s]{{0,15}}(?:closing\s+of\s+the\s+call|closing\s+date|application\s+deadline|deadline|son\s+ba[şs]vuru(?:\s+tarihi)?)",
        # 2. Sonra etiketin hemen SONRASINDAKİ tarihe bak (araya başka kelimeler girmeden)
        rf"(?:son\s+ba[şs]vuru(?:\s+tarihi)?|application\s+deadline|closing\s+date|closing\s+of\s+the\s+call|deadline)\s*[:\-–]?\s*({date_pat})",
    ]

    chosen_date = None
    for pat in patterns:
        match = re.search(pat, clean_text, re.I)
        if match:
            c_dates = [d for d in parse_tr_dates(match.group(1)) if d in fallback_dates]
            if c_dates:
                chosen_date = c_dates[0]
                break

    if not chosen_date:
        chosen_date = fallback_dates[-1]

    # Sayfada başvurunun kapandığı açıkça yazılıysa gelecekteki jüri/tören tarihini son tarih olarak alma
    closed_phrases = (
        "call for application is now closed",
        "call is now closed",
        "applications are now closed",
        "applications are closed",
        "submissions are closed",
        "basvurular sona ermistir",
        "basvurular kapanmistir",
        "basvuru suresi dolmustur",
        "basvuru suresi sona ermistir",
    )
    today_str = datetime.utcnow().strftime("%Y-%m-%d")
    if chosen_date >= today_str and any(p in normalize_text(text) for p in closed_phrases):
        past_dates = [d for d in fallback_dates if d < today_str]
        if past_dates:
            return past_dates[-1]

    return chosen_date


def extract_dates_from_pdf(pdf_url):
    try:
        resp = requests.get(pdf_url, headers=HEADERS, timeout=25, verify=False)
        resp.raise_for_status()
        reader = PdfReader(BytesIO(resp.content))
        text = " ".join((page.extract_text() or "") for page in reader.pages[:2])
        return parse_tr_dates(text), text
    except Exception as e:
        print(f"PDF okuma hatası ({pdf_url}): {e}")
        return [], ""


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


def fetch_award_source(source):
    """Ana sayfayı ve varsa güncel/gelecek yıl alt linklerini tarayıp ödül çağrılarını çıkarır."""
    kurum = source["kurum"]
    ad = source["ad"]
    page_url = source["url"]
    exclude_keywords = source.get("exclude_keywords")

    if is_non_call_link(ad, page_url):
        print(f"{ad}: Tören/haber/ilan filtresiyle baştan elendi.")
        return []

    current_year = datetime.utcnow().year
    target_years = [str(current_year), str(current_year + 1)]
    today_str = datetime.utcnow().strftime("%Y-%m-%d")
    results = []

    resp = fetch_url_with_retry(page_url)
    if resp is None:
        return []

    soup = clean_soup(BeautifulSoup(resp.text, "html.parser"))

    h1_tag = soup.find("h1")
    h1_text = h1_tag.get_text(" ", strip=True) if h1_tag else ""

    # H1 başlığı tören/kazanan duyurusuysa bu sayfayı komple atla
    if h1_text and is_non_call_link(h1_text, page_url):
        print(f"{ad} ({h1_text}): Tören/kazanan duyurusu (elendi).")
        return []

    # Buton metni ("To know more about it" vb.) yerine gerçek H1 başlığını al
    generic_texts = ("to know more", "detayli bilgi", "tiklay", "read more", "more info")
    if h1_text and len(h1_text) > 5 and any(g in normalize_text(ad) for g in generic_texts):
        ad = f"{ad.split(' - ')[0]} - {h1_text[:55]}"

    page_domain = urlparse(page_url).netloc

    # 1. Aşama: Sayfa içinde güncel/gelecek yıl içeren, aynı alan adındaki alt linkleri keşfet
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
        if any(y in combined for y in target_years):
            if full_url not in seen_urls and full_url.rstrip("/") != page_url.rstrip("/"):
                seen_urls.add(full_url)
                yearly_links.append((text or ad, full_url))

    main_text = soup.get_text(" ", strip=True)
    if exclude_keywords and any(normalize_text(k) in normalize_text(main_text) for k in exclude_keywords):
        print(f"{ad}: Hariç tutma filtresiyle elendi.")
        return []

    # 2. Aşama: Alt link varsa içlerinden tarih çek
    for link_text, detail_url in yearly_links[:4]:
        if detail_url.lower().endswith(".pdf"):
            dates, d_text = extract_dates_from_pdf(detail_url)
            if not is_valid_application_page(link_text, detail_url, d_text, exclude_keywords):
                continue
        else:
            d_resp = fetch_url_with_retry(detail_url, timeout=20)
            if not d_resp:
                continue
            d_soup = clean_soup(BeautifulSoup(d_resp.text, "html.parser"))
            d_h1 = d_soup.find("h1").get_text(" ", strip=True) if d_soup.find("h1") else ""
            d_text = d_soup.get_text(" ", strip=True)

            if not is_valid_application_page(f"{link_text} {d_h1}", detail_url, d_text, exclude_keywords):
                continue
            dates = parse_tr_dates(d_text)

        dates = [d for d in dates if d[:4] in target_years]
        if not dates:
            continue

        end_date = extract_deadline_from_text(d_text, dates)
        earlier_dates = [d for d in dates if d < end_date]
        start_date = earlier_dates[0] if earlier_dates else (today_str if today_str < end_date else end_date)
        slug = re.sub(r"[^a-zA-Z0-9]+", "-", detail_url.strip("/"))[-30:]

        results.append({
            "id": f"odul-{kurum.lower()}-{slug}",
            "kurum": kurum,
            "baslik": ad if len(link_text) < 8 else f"{ad} ({link_text[:30]})",
            "program_adi": f"{ad} - {link_text}",
            "surekli_acik": False,
            "baslangic": start_date,
            "bitis": end_date,
            "url": detail_url,
        })

    # 3. Aşama: Alt linkten tarih çıkmadıysa, gerçek başvuru sayfası olması şartıyla ana sayfa metninden tarih çek
    if not results and is_valid_application_page(f"{ad} {h1_text}", page_url, main_text, exclude_keywords):
        main_dates = [d for d in parse_tr_dates(main_text) if d[:4] in target_years]
        if main_dates:
            end_date = extract_deadline_from_text(main_text, main_dates)
            earlier_dates = [d for d in main_dates if d < end_date]
            start_date = earlier_dates[0] if earlier_dates else (today_str if today_str < end_date else end_date)
            slug = re.sub(r"[^a-zA-Z0-9]+", "-", ad.lower())[:35]
            results.append({
                "id": f"odul-{kurum.lower()}-{slug}",
                "kurum": kurum,
                "baslik": ad,
                "program_adi": ad,
                "surekli_acik": False,
                "baslangic": start_date,
                "bitis": end_date,
                "url": page_url,
            })

    print(f"{ad}: {len(results)} kayıt bulundu.")
    return results


def fetch_hub_awards(source):
    """Ana ödül sayfasını ve altındaki tüm ödül/program linklerini (3 katmanlı) tarar."""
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

    # 1. Katman: Alt ödül/program sayfalarını keşfet
    allow_domain = source.get("allow_domain", False)
    hub_domain = urlparse(hub_url).netloc
    keywords = [normalize_text(k) for k in (source.get("keywords") or [])]
    sub_pages = []
    seen = {hub_url}

    for a in soup.find_all("a", href=True):
        text = " ".join(a.get_text(" ", strip=True).split())
        full_url = urljoin(base_prefix, a["href"]).split("#")[0].rstrip("/")

        # Tören, kazanan, sonuç veya atama ilanlarını daha hub seviyesinde ele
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

    # 2. ve 3. Katman: Keşfedilen alt sayfaları tara
    for sub in sub_pages[:20]:
        results.extend(fetch_award_source(sub))

    # Alt sayfalardan kayıt çıkmadıysa ana sayfanın kendi içindeki tarihleri kontrol et
    if not results:
        results.extend(fetch_award_source(source))

    return results


def fetch_tubitak_odul_portal():
    """oduller.tubitak.gov.tr portalındaki aktif ödül tablosunu okur (ARDEB-PBS ile aynı şablon)."""
    portal_url = "https://oduller.tubitak.gov.tr/odulBasvurulari/odulBasvurulari.htm"
    today_str = datetime.utcnow().strftime("%Y-%m-%d")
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
    today_str = datetime.utcnow().strftime("%Y-%m-%d")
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
    today = datetime.now()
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

        block_text = re.sub(
            r"([A-Za-z]+\s+\d{1,2})\s*[-–—]\s*([A-Za-z]+\s+\d{1,2},?\s*(\d{4}))",
            r"\1, \3 - \2",
            block_text,
        )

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
            return json.load(f)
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
    today_str = datetime.utcnow().strftime("%Y-%m-%d")
    archived = load_archived_awards()

    ams_fetched = fetch_ams_awards()
    fetched = fetch_tubitak_odul_portal() + fetch_tuseb_awards() + ams_fetched
    for source in AWARD_SOURCES:
        if source.get("hub"):
            fetched.extend(fetch_hub_awards(source))
        else:
            fetched.extend(fetch_award_source(source))

    # AMS başarıyla çekildiyse, aktif eski AMS kayıtlarını arşivden temizle
    if ams_fetched:
        archived = [
            a for a in archived
            if not (a.get("kurum") == "AMS" and (a.get("bitis") or "") >= today_str)
        ]

    manual = load_manual_awards()

    # ID bazlı birleştirme (Öncelik: Arşiv < Güncel < Manuel)
    merged = {}
    for item in archived + fetched + manual:
        merged[item["id"]] = item

    # Genel temizlik, tören/kazanan/atama elemesi ve URL bazlı mükerrer engelleme
    final_list = []
    seen_urls = set()
    for item in merged.values():
        combined_norm = normalize_text(
            f"{item.get('baslik', '')} {item.get('program_adi', '')} {item.get('url', '')}"
        )

        if item.get("kurum") == "AMS" and any(k in combined_norm for k in AMS_EXCLUDE_TITLE_KEYWORDS):
            continue
        if any(k in combined_norm for k in NON_CALL_URL_TITLE_KEYWORDS):
            continue

        norm_url = (item.get("url") or "").strip().rstrip("/").lower()
        # Portal ana URL'sini paylaşan (TÜSEB TBYS / TÜBİTAK Portal gibi) çoklu kayıtları ezme
        is_shared_portal = norm_url in (
            "https://tbys.tuseb.gov.tr",
            "https://oduller.tubitak.gov.tr/odulbasvurulari/odulbasvurulari.htm",
        )
        if norm_url and not is_shared_portal:
            if norm_url in seen_urls:
                continue
            seen_urls.add(norm_url)

        for field in ("baslik", "program_adi"):
            if item.get(field):
                item[field] = re.sub(r"\s*\.(pdf|docx?|xlsx?)$", "", item[field], flags=re.IGNORECASE).strip()

        final_list.append(item)

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(final_list, f, ensure_ascii=False, indent=2)

    print(f"Toplam {len(final_list)} akademik ödül {OUTPUT_FILE} dosyasına kaydedildi.")


if __name__ == "__main__":
    main()
