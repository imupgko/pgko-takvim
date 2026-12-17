import html
import json
import os
import smtplib
import subprocess
from datetime import datetime, timezone
from email.message import EmailMessage

FILES = [
    ("cagrilar.json", "Yeni / Güncellenen Proje Çağrıları"),
    ("oduller.json", "Yeni / Güncellenen Akademik Ödüller"),
]
PENDING_FILE = "kontrol_bekleyen_oduller.json"


def utc_today_str():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def normalize_url_key(url):
    return (url or "").strip().rstrip("/").lower()


def load_json_from_git_head(filename):
    """Bir önceki commit'teki (dünkü) JSON kaydını okur."""
    try:
        res = subprocess.run(
            ["git", "show", f"HEAD:{filename}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        data = json.loads(res.stdout)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def load_json_from_disk(filename):
    """Yeni taranmış güncel JSON dosyasını okur."""
    if not os.path.exists(filename):
        return []
    try:
        with open(filename, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def find_changes(filename, today_str=None):
    """Yeni eklenen aktif kayıtları, geçmişten aktife dönenleri ve süresi uzayan aktif çağrıları bulur."""
    old_items = load_json_from_git_head(filename)
    new_items = load_json_from_disk(filename)

    if not old_items:
        return []

    old_by_id = {item["id"]: item for item in old_items if item.get("id")}
    today_str = today_str or utc_today_str()
    changes = []

    for item in new_items:
        item_id = item.get("id")
        if not item_id:
            continue

        is_always_open = bool(item.get("surekli_acik"))
        new_bitis = item.get("bitis") or ""
        is_active_now = is_always_open or (bool(new_bitis) and new_bitis >= today_str)

        if item_id not in old_by_id:
            if is_active_now:
                entry = dict(item)
                entry["_durum"] = "Yeni"
                changes.append(entry)
            continue

        old_item = old_by_id[item_id]
        old_always_open = bool(old_item.get("surekli_acik"))
        old_bitis = old_item.get("bitis") or ""

        # Sürekli açık kayıtların günlük tarih kaymasını bildirme
        if old_always_open and is_always_open:
            continue

        # Daha önce süresi geçmiş görünüp şimdi aktifleşen (örn. tarih düzeltmesi yapılan) kayıt
        if not old_always_open and old_bitis and old_bitis < today_str and is_active_now:
            entry = dict(item)
            entry["_durum"] = "Tarihi Güncellendi / Yeniden Açık"
            entry["_eski_bitis"] = old_bitis
            changes.append(entry)
        # Hâlihazırda açık olan çağrının bitiş tarihi uzatıldıysa
        elif not old_always_open and not is_always_open and old_bitis >= today_str and new_bitis > old_bitis:
            entry = dict(item)
            entry["_durum"] = "Son Başvuru Uzatıldı"
            entry["_eski_bitis"] = old_bitis
            changes.append(entry)

    return changes


def find_new_pending():
    """HEAD'de henüz bulunmayan, manuel kontrol gerektiren aday sayfaları döner."""
    old_pending = load_json_from_git_head(PENDING_FILE)
    new_pending = load_json_from_disk(PENDING_FILE)

    old_urls = {normalize_url_key(x.get("url")) for x in old_pending if x.get("url")}
    added = []
    for item in new_pending:
        u = normalize_url_key(item.get("url"))
        if u and u not in old_urls:
            added.append(item)
    return added


def build_email_content(sections, pending_items):
    plain_lines = ["PGKO Takip Sisteminde bildirim gerektiren güncellemeler tespit edildi:\n"]
    html_parts = [
        "<html><body style='font-family:Segoe UI,Arial,sans-serif;color:#1f2937;'>",
        "<h2 style='color:#111827;'>PGKO – Çağrı ve Ödül Takip Bildirimi</h2>",
    ]

    for section_title, items in sections:
        plain_lines.append(f"=== {section_title} ({len(items)}) ===")
        html_parts.append(f"<h3 style='color:#1d4ed8;margin-top:20px;'>{html.escape(section_title)} ({len(items)})</h3><ul>")

        for item in items:
            kurum = item.get("kurum", "")
            baslik = item.get("baslik", "İsimsiz")
            program = item.get("program_adi", "")
            url = item.get("url", "#")
            durum = item.get("_durum", "Yeni")
            eski_bitis = item.get("_eski_bitis")
            tarih = (
                "Sürekli Açık"
                if item.get("surekli_acik")
                else f"{item.get('baslangic', '-')} → {item.get('bitis', '-')}"
            )
            durum_not = f" [{durum}: eski bitiş {eski_bitis}]" if eski_bitis else (f" [{durum}]" if durum != "Yeni" else "")

            plain_lines.append(f"- [{kurum}] {baslik}{durum_not} ({tarih})\n  {url}")
            badge_html = (
                f" <span style='font-size:11px;background:#fef3c7;color:#92400e;padding:2px 6px;border-radius:4px;'>"
                f"{html.escape(durum)}"
                f"{f' (eski: {html.escape(eski_bitis)})' if eski_bitis else ''}</span>"
                if durum != "Yeni"
                else ""
            )
            program_html = (
                f"<br><small style='color:#4b5563;'>{html.escape(program)}</small>"
                if program and program != baslik
                else ""
            )
            html_parts.append(
                f"<li style='margin-bottom:10px;'>"
                f"<strong>[{html.escape(kurum)}]</strong> "
                f"<a href='{html.escape(url, quote=True)}' target='_blank'>{html.escape(baslik)}</a>"
                f"{badge_html}"
                f"{program_html}"
                f"<br><span style='font-size:12px;color:#6b7280;'>Tarih: {html.escape(tarih)}</span>"
                f"</li>"
            )

        plain_lines.append("")
        html_parts.append("</ul>")

    if pending_items:
        plain_lines.append(f"=== Kontrol Gerektiren Ödül Sayfaları ({len(pending_items)}) ===")
        plain_lines.append("Gerçek bir ödülse aşağıdaki taslağı manuel_oduller.json içine yapıştırıp tarihleri düzenleyin:\n")
        html_parts.append(
            f"<h3 style='color:#b45309;margin-top:24px;'>Kontrol Gerektiren Ödül Sayfaları ({len(pending_items)})</h3>"
            "<p style='font-size:13px;color:#4b5563;'>Bu sayfalarda ödül/başvuru sinyali bulundu ancak tarihler güvenle doğrulanamadığı için "
            "<code>oduller.json</code> dosyasına eklenmedi. Gerçek bir ödülse taslağı <code>manuel_oduller.json</code> dosyasına ekleyip tarihleri güncelleyebilirsiniz.</p><ul>"
        )

        for p in pending_items:
            kurum = p.get("kurum", "")
            baslik = p.get("baslik", "İsimsiz")
            url = p.get("url", "#")
            sebep = p.get("sebep", "")
            bulunan = ", ".join(p.get("bulunan_tarihler") or []) or "-"
            taslak_json = json.dumps(p.get("taslak") or {}, ensure_ascii=False, indent=2)

            plain_lines.append(
                f"- [{kurum}] {baslik}\n  URL: {url}\n  Sebep: {sebep}\n  Metinde görülen tarihler: {bulunan}\n{taslak_json}\n"
            )
            html_parts.append(
                f"<li style='margin-bottom:14px;'>"
                f"<strong>[{html.escape(kurum)}]</strong> "
                f"<a href='{html.escape(url, quote=True)}' target='_blank'>{html.escape(baslik)}</a>"
                f"<br><span style='font-size:12px;color:#92400e;'>Sebep: {html.escape(sebep)}</span>"
                f"<br><span style='font-size:12px;color:#6b7280;'>Metinde görülen tarihler: {html.escape(bulunan)}</span>"
                f"<pre style='background:#f3f4f6;padding:8px;border-radius:6px;font-size:11px;overflow-x:auto;'>{html.escape(taslak_json)}</pre>"
                f"</li>"
            )

        html_parts.append("</ul>")

    html_parts.append("</body></html>")
    return "\n".join(plain_lines), "".join(html_parts)


def main():
    sections = []
    total_changes = 0

    for filename, label in FILES:
        changed = find_changes(filename)
        if changed:
            sections.append((label, changed))
            total_changes += len(changed)

    new_pending = find_new_pending()

    if total_changes == 0 and not new_pending:
        print("Bildirim gerektiren yeni/güncellenen kayıt veya kontrol bekleyen sayfa yok, e-posta gönderilmedi.")
        return

    mail_user = os.environ.get("MAIL_USER")
    mail_pass = os.environ.get("MAIL_PASS")
    mail_to = os.environ.get("MAIL_TO")

    if not all([mail_user, mail_pass, mail_to]):
        print("Uyarı: MAIL_USER, MAIL_PASS veya MAIL_TO tanımlı değil; e-posta atlandı.")
        return

    recipients = [addr.strip() for addr in mail_to.split(",") if addr.strip()]
    plain_body, html_body = build_email_content(sections, new_pending)

    if total_changes > 0 and new_pending:
        subject = f"PGKO Bildirim: {total_changes} Yeni/Güncellenen Kayıt, {len(new_pending)} Kontrol Bekleyen"
    elif total_changes > 0:
        subject = f"PGKO Bildirim: {total_changes} Yeni / Güncellenen Çağrı ve Ödül"
    else:
        subject = f"PGKO Bildirim: {len(new_pending)} Sayfa Kontrol Gerektiriyor"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = mail_user
    msg["To"] = ", ".join(recipients)
    msg.set_content(plain_body)
    msg.add_alternative(html_body, subtype="html")

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(mail_user, mail_pass)
        smtp.send_message(msg)

    print(f"E-posta gönderildi ({total_changes} kayıt değişikliği, {len(new_pending)} kontrol bekleyen).")


if __name__ == "__main__":
    main()
