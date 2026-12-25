import os
import json
import urllib.request
from datetime import datetime, timezone, timedelta

SUPABASE_URL = "https://itlbyruapabftiusjfng.supabase.co"
SUPABASE_ANON_KEY = "sb_publishable_6hCNjUekJY_QoKS4ux5aDA_FGcDo_Xs"
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
APP_URL = "https://erengermen7-bayt.github.io/Muti-hal-bot/"

TR_TZ = timezone(timedelta(hours=3))
TODAY = datetime.now(TR_TZ).strftime("%Y-%m-%d")

BASE_TEMPS = {
    "Ispanak": 2,
    "Bezelye": 4,
    "Brokoli": 5,
    "Karnabahar": 5,
    "Brüksel Lahanası": 5,
    "Patates": 7,
    "Soğan": 7,
}

def get_wind_name(deg):
    if deg is None:
        return "-"
    d = (float(deg) % 360 + 360) % 360
    if d >= 337.5 or d < 22.5: return "Yıldız (K)"
    if d < 67.5: return "Poyraz (KD)"
    if d < 112.5: return "Gündoğusu (D)"
    if d < 157.5: return "Keşişleme (GD)"
    if d < 202.5: return "Kıble (G)"
    if d < 247.5: return "Lodos (GB)"
    if d < 292.5: return "Günbatısı (B)"
    return "Karayel (KB)"

def fetch_json(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))

def send_ntfy(title, message, priority="default", tags="seedling"):
    if not NTFY_TOPIC:
        print("NTFY_TOPIC boş, bildirim atlanıyor.")
        return
    url = f"https://ntfy.sh/{NTFY_TOPIC}"
    req = urllib.request.Request(
        url,
        data=message.encode("utf-8"),
        headers={
            "Title": title,
            "Priority": priority,
            "Tags": tags,
            "Click": APP_URL,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        print(f"Bildirim gönderildi ({resp.status}): {title}")

def supabase_get(table, query=""):
    url = f"{SUPABASE_URL}/rest/v1/{table}?select=*{query}"
    headers = {
        "apikey": SUPABASE_ANON_KEY,
    }
    return fetch_json(url, headers=headers)

def check_plans():
    try:
        plans = supabase_get("takvim_plan", f"&tarih=eq.{TODAY}")
    except Exception as e:
        print("Takvim okunamadı:", e)
        return
    if not plans:
        print("Bugün takvim planı yok.")
        return
    lines = [f"• {p.get('icerik', '')}" for p in plans]
    send_ntfy(
        title=f"ESAHA Takvim ({TODAY})",
        message="Bugün planında şunlar var:\n" + "\n".join(lines),
        priority="default",
        tags="calendar",
    )

def check_weather_and_gdd():
    try:
        parseller = supabase_get("parseller")
    except Exception as e:
        print("Parseller okunamadı:", e)
        return

    for p in parseller:
        enlem = p.get("enlem")
        boylam = p.get("boylam")
        if not enlem or not boylam:
            continue

        adi = p.get("adi", "Parsel")
        urun = p.get("urun", "-")
        yer = " / ".join([x for x in [p.get("sehir"), p.get("mevki")] if x])

        # 1) Hava riskleri (önümüzdeki 2 gün)
        try:
            w_url = (
                f"https://api.open-meteo.com/v1/forecast?"
                f"latitude={enlem}&longitude={boylam}"
                f"&daily=temperature_2m_min,precipitation_sum,wind_speed_10m_max,wind_direction_10m_dominant"
                f"&timezone=auto&forecast_days=2"
            )
            w = fetch_json(w_url)
            daily = w.get("daily", {})
            t_mins = daily.get("temperature_2m_min", [])
            rains = daily.get("precipitation_sum", [])
            winds = daily.get("wind_speed_10m_max", [])
            w_dirs = daily.get("wind_direction_10m_dominant", [])

            if t_mins and min(t_mins) <= 2:
                send_ntfy(
                    title=f"Zirai Don Uyarisi: {adi}",
                    message=f"{adi} ({urun} - {yer}) parselinde sıcaklık {min(t_mins):.1f}°C'ye düşecek!",
                    priority="high",
                    tags="snowflake,warning",
                )

            if winds and max(winds) >= 40:
                idx = winds.index(max(winds))
                w_name = get_wind_name(w_dirs[idx] if idx < len(w_dirs) else None)
                send_ntfy(
                    title=f"Sert Ruzgar Uyarisi: {adi}",
                    message=f"{adi} ({urun} - {yer}) parselinde {max(winds):.0f} km/sa hızında {w_name} bekleniyor.",
                    priority="default",
                    tags="wind_face",
                )

            if rains and max(rains) >= 15:
                send_ntfy(
                    title=f"Siddetli Yagis: {adi}",
                    message=f"{adi} ({urun} - {yer}) parselinde {max(rains):.1f} mm yağış bekleniyor.",
                    priority="default",
                    tags="rain_cloud",
                )
        except Exception as e:
            print(f"Hava kontrol hatası ({adi}):", e)

        # 2) Bezelye Hedef GDD kontrolü (150 ve 50 GDD kala)
        hedef_gdd = p.get("hedef_gdd")
        ekim = p.get("ekim_tarihi")
        if urun == "Bezelye" and hedef_gdd and ekim and ekim <= TODAY:
            try:
                t_base = BASE_TEMPS.get(urun, 4)
                g_url = (
                    f"https://archive-api.open-meteo.com/v1/archive?"
                    f"latitude={enlem}&longitude={boylam}"
                    f"&start_date={ekim}&end_date={TODAY}"
                    f"&hourly=temperature_2m&timezone=auto"
                )
                g = fetch_json(g_url)
                temps = g.get("hourly", {}).get("temperature_2m", [])
                hourly_gdd = sum(max(0.0, float(t) - t_base) / 24.0 for t in temps if t is not None)
                kalan = float(hedef_gdd) - hourly_gdd
                cins = p.get("cins") or "-"

                if 0 < kalan <= 55:
                    send_ntfy(
                        title=f"Bezelye GDD: {adi} (50 Kaldi!)",
                        message=f"{adi} ({cins}) parselinde hedef {hedef_gdd} GDD'ye {kalan:.0f} GDD kaldı. (Mevcut: {hourly_gdd:.0f})",
                        priority="high",
                        tags="green_circle",
                    )
                elif 125 <= kalan <= 160:
                    send_ntfy(
                        title=f"Bezelye GDD: {adi} (150 Kaldi)",
                        message=f"{adi} ({cins}) parselinde hedef {hedef_gdd} GDD'ye {kalan:.0f} GDD kaldı. (Mevcut: {hourly_gdd:.0f})",
                        priority="default",
                        tags="green_circle",
                    )
                elif kalan <= 0:
                    send_ntfy(
                        title=f"Bezelye Hedef GDD Tamam: {adi}",
                        message=f"{adi} ({cins}) parseli {hedef_gdd} GDD hedefine ulaştı! (Mevcut: {hourly_gdd:.0f})",
                        priority="high",
                        tags="dart,white_check_mark",
                    )
            except Exception as e:
                print(f"GDD kontrol hatası ({adi}):", e)

if __name__ == "__main__":
    print(f"ESAHA bildirim kontrolü başlıyor ({TODAY})...")
    check_plans()
    check_weather_and_gdd()
    print("Tamamlandı.")
