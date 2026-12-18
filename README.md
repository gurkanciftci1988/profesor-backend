# Profesör Backend — v0.1.0 (Atlas AI tasarımı)

Flutter uygulamasının sözleşmesine birebir uyan FastAPI servisi:
`POST /v1/assistant`, `POST /v1/tts`, `GET /health`, `POST /v1/search`.
Bilgi tabanı, arama motoru, sistem talimatı, hesap araçları ve Gemini anahtar
havuzu **Atlas — Transformatör Mühendisliği Asistanı** projesinden port edildi
(`$HOME/Documents/Qoder/2026-11-11/31be55bb`).

## Atlas'tan alınanlar

| Parça | Kaynak | Bu depoda |
| --- | --- | --- |
| Bilgi tabanı (85 kayıt, 118 standart: 25 IEC, 16 IEEE, 7 AB/EN, 11 TR, 26 mühendislik) | `kb-iec/ieee/eu/tr/eng.js` | `data/atlas_kb.json` |
| Türkçe normalizasyon, eş anlamlılar, kod araması, ağırlıklı puanlama, bağlam derleme | `kb.js` | `kb.py` (JS sürümüyle birebir aynı puanlar) |
| Sistem talimatı (mühendislik kuralları, shall/should, birimler, TR/IEC/IEEE farkları, güvenlik) | `kb.js systemPrompt` | `app.py PROMPT_BASE` (Profesör persona + JSON çıktı sözleşmesine uyarlı) |
| Gemini çağrısı, çoklu anahtar havuzu, model düşüşü (`gemini-3.6-flash` → `gemini-3.5-flash-lite`), 429/401/5xx soğutma | `server.py open_ai_upstream`, `atlas-ai.json` | `gemini.py`, `atlas-ai.json` |
| Yerel cevap: kısa devre akımı ve verim/PEI hesaplayıcıları | `kb.js tryShortCircuit/tryEfficiency` | `app.py` |
| Ses kaydı → metin | — | Gemini `inline_data` ile (`transcribe_audio`) |

Gemini anahtar havuzu Atlas'ın `atlas-ai.json` dosyasının bir kopyasıdır
(`chmod 600`). Soğutma durumları bu kopyada tutulur; Atlas'ın kendi dosyası
değişmez.

Sesli asistanda gecikme için yanıt modeli varsayılan olarak `lite`
(`gemini-3.5-flash-lite`, ~4-5 sn) seçilidir; `standart` seçilirse yedek olarak
yine `lite`'a düşer (`ASSISTANT_MODEL=standart`). Türkçe konuşma sorularındaki
ekler için Atlas'ın arama motoruna ek çekim düşürme (stemming) ve `iec-60076-1`
kaydına eksik "sargı direnci" etiketleri eklendi.

## Akış

1. Soru `data/atlas_kb.json` içinde Atlas'ın ağırlıklı puanlamasıyla aranır
   (puan ≥ 10 olan en iyi 6 kayıt; normalizasyon, eş anlamlılar, Türkçe çekim
   düşürme, IEC/IEEE/EN kod eşleşmesi ve tam ifade bonusu dahil).
2. En iyi 5 kayıt (`buildContext`, en fazla 9000 karakter) sistem talimatının
   sonuna "DOĞRULANMIŞ KAYNAKLAR" olarak eklenir.
3. Gemini JSON yanıtı döndürür (`mode`, `expression`, `reply_text`,
   `standard_ref`, `checklist_items`).
4. Sunucu `standard_ref` içindeki standart numarasını kaynak listesiyle
   karşılaştırır (AB↔EU, TS EN↔EN takma adlarıyla). Listede yoksa referans
   silinir, checklist'e "Referans doğrulanamadı" eklenir. Madde numarası yalnızca
   eşleşen kayıtta isteğe bağlı `clauses` alanı varsa korunur; yoksa atılır ve
   modelin yazdığı metin değil bilgi tabanındaki standart adı kullanılır.
5. Teknik her yanıt (`transformer_expert`, `meeting_note`, `screen_message`,
   doğrulanmış referansı olan ya da sorusunda teknik terim geçen) üç parçayla biter:
   önce "İlgili standart/mevzuat: …." satırı (referans doğrulandıysa), sonra kapanış
   notu — madde doğrulandıysa "Bu maddeyi incelemenizi öneriyorum.", doğrulanmadıysa
   "Madde numarası bilgi tabanında doğrulanamadı; bu standardın ilgili maddesini
   incelemenizi öneriyorum.", referans yoksa "Bu soru için doğrulanmış bir standart
   maddesi bulunamadı; kaynağı kendiniz incelemenizi öneriyorum." — sonra da
   "Detay ister misin?" teklifi. Gündelik sohbete bu üç parça da eklenmez. Modelin
   kendi yazdığı standart satırı, kapanış notu ve teklif cümlesi sunucu tarafından
   silinir; böylece tekrar oluşmaz. `speak_text` aynı ekleri kısa biçimde alır
   ("İlgili standart: ….").
6. Anahtar yoksa veya tüm çağrılar başarısızsa yerel yedek devreye girer:
   hesaplayıcılar → bilgi tabanı özeti + kontrol listesi (puan ≥ 15) → kapsam
   mesajı.
7. Sesli akış: `audio_base64` → Gemini ile transkripsiyon → yukarıdaki akış →
   `TTS_ENABLED=1` ise `audio_url` döner. Varsayılan motor `TTS_ENGINE=gemini`:
   seçilen kadın sesi (`TTS_GEMINI_VOICE`, varsayılan `Achernar`) metni İngilizce
   üslup yönergesiyle okur, 24 kHz PCM WAV'a sarılıp `data:audio/wav;base64,...`
   olarak gömülür; kota dolunca ya da hata olursa edge-tts `tr-TR-EmelNeural`
   sesine (macOS'ta `say` yedeği) düşer. Aynı metin süreç içinde önbelleğe
   alınır. `TTS_INLINE=0` ise edge sesi dosya olarak sunulur.
8. Sohbet geçmişi sunucuda tutulmaz: uygulama son turları cihazda saklar ve her
   istekte `history: [{role, text}]` olarak gönderir. Sunucu bunları modelin
   çok turlu bağlamına ekler, yanıtta `heard_text` (duyulan/verilen metin)
   döner. Geçmiş sunucu yeniden başlasa da kaybolmaz.

### Atlas kuralları (kademeli yanıt)

Atlas sohbet botunun kuralları, "trafo sorusu değilse cevap verme" kuralı hariç,
bu servise uyarlandı:

- **Varsayılan yanıt kısa:** `reply_text` en fazla 5 cümle ya da 3 madde
  (yaklaşık 90 kelime); gerekçe, hesap, tablo, test adımları ve örnek yazılmaz.
  `speak_text` 1-3 cümle ve en fazla 40 kelimedir, liste içermez.
- **Detay modu:** kullanıcı detay isterse yanıt düz metin ve yapılandırılmış gelir
  (başlıklar ayrı satırda, formüller ayrı satırda, adımlar numaralı; üst sınır
  yaklaşık 600 kelime). Teklif cümlesi tekrarlanmaz, kaynak cümlesi eklenir.
- **Detay tetikleyicileri:** önceki yanıt "Detay ister misin?" diye bittiyse onay
  sözcükleri (`evet`, `tamam`, `olur`, `tabii`, `detay`, `devam`, `anlat`,
  `açıkla`, `göster`, `lütfen`, `ayrıntı`, `yes`, `ok`, `details`; en fazla 80
  karakter) detayı açar ve konu önceki sorudur. Teklif olmadan da açık ifadeler
  ("detaylı anlat", "adım adım", "prosedürü yaz", "karşılaştır", "tablo halinde",
  "hesabı göster", "daha fazla detay") detayı açar.
- **"Hayır":** kullanıcı "hayır", "kısa yeter" ya da "no" derse önceki yanıt
  tekrarlanmaz, yeni konuya geçilir.
- **Şartname:** yüklü şartname olmadığı için yanıt genel IEC/IEEE bilgisiyle verilir;
  teknik yanıtta genel bilgi `[Genel IEC bilgisi]` etiketiyle ayrılır ve hangi ülke
  ya da firma şartnamesinin uygulanacağı sorulur.
- **Fabrika kapsamı:** ham madde tedariği, bobinaj ve sarım, çekirdek montajı,
  tanklama, laboratuvar testleri, kalite güvence onayları ve sevkiyat süreçleri
  kapsama alındı.
- **Sayısal sınır:** deney prosedüründeki akım oranı, süre, sıcaklık gibi sayısal
  değerler de bilgi tabanında yoksa yazılmaz ya da "yaygın uygulama, kaynak
  doğrulanmadı" diye işaretlenir.
- Model çıktı sınırı `maxOutputTokens = 4096` (Atlas ile aynı).

### Kişilik, web araması ve duygu

- **Üslup:** telefonda yaşayan kişisel asistan; samimi, enerjik, esprili ama
  arıza/güvenlik/kritik test sorularında önce net teknik bilgi. Yapay nezaket
  kalıpları ("Size nasıl yardımcı olabilirim?") yok.
- **Web araması:** yalnız teknik sorularda `google_search` aracı açılır
  (KB eşleşmesi, `mode_hint=transformer_expert` ya da teknik ipucu). Aramalı
  çağrıda JSON modu kapalıdır, JSON metinden çıkarılır. Lisanslı standart
  metni kopyalanmaz; "standartta yok" denmeden önce arama denenir.
- **Arama kotası:** aramalı çağrı başarısız olursa yanıt aramasız üretilir ve
  arama 1 saat (`SEARCH_RETRY_SECONDS`) boyunca denenmez.
- **Duygu:** yanıtta `emotion` alanı döner (`neutral`, `smile`, `laugh`,
  `serious`, `sad`, `cute`). Uygulama bunu figürün tepkisine eşler: `sad` üzgün
  tepki, `smile`/`cute`/`laugh` sevimli tepki (`laugh` ayrıca konuşma sırasında
  kahkaha aksanı), `serious` teknik odak ifadesi.
- **Telefon kontrolü:** tanımlı cihaz aracı yoktur; yapılmayan bir iş yapılmış
  gibi anlatılmaz, gereken izin samimi biçimde açıklanır. Geri alınamaz ya da
  dışa dönük işlerde kısa onay istenir.

### Madde numarası nasıl eklenir

Bilgi tabanında bugün madde numarası yoktur; bu yüzden yanıtlar standart adını
verir, madde numarasını uydurmaz. Doğrulanmış madde numaraları eklendiğinde
sistem kendiliğinden "İlgili madde: IEC 60076-1 / Madde 11.2" biçimine geçer:
ilgili kayda `clauses` alanı ekleyin, ör. `"clauses": ["Madde 11.2 — kısa devre
testi"]`. `kb.clauses_of()` yalnızca bu alandaki maddeleri doğrulanmış sayar.

### Deney soruları

Transformatör deney sorularında (sargı direnci, uygulanan gerilim, indüksiyon ve
kısmi deşarj, oran ve bağlantı grubu, empedans ve yük kaybı, boşta kayıp, darbe
deneyleri) sistem talimatı yanıtı IEC'ye göre ister: genel hükümler ve rutin
deneyler → IEC 60076-1, dielektrik deneyler → IEC 60076-3, deney teknikleri →
IEC 60060, kısmi deşarj ölçümü → IEC 60270. Aynı konuda IEEE kaydı da eşleşirse
IEC esas alınır, IEEE yalnızca tamamlayıcı saha kılavuzu olarak anılır.

Bu deneyler için eklenen kayıtlar (`test-*`, toplam 7) `dogrulama: ilk_gecis`
alanıyla işaretlidir ve sayısal sınır içermez; yalnızca bilgi tabanında zaten
olan değerlere atıf yaparlar. Kayıt durumu bağlama yazıldığı için model kesin
sınırı standarttan doğrulanması gerektiğini belirtir. Sahibi doğruladığında
`dogrulama` alanı kaldırılmalıdır.

## Çalıştırma (yerel)

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # ilk sefer
ASSISTANT_TOKEN=<token> TTS_ENABLED=1 PUBLIC_BASE_URL=http://192.168.1.50:8000 \
  .venv/bin/uvicorn app:app --host 0.0.0.0 --port 8000
```

`.env.example` diğer değişkenleri listeler.

## Bulutta çalıştırma (Render ücretsiz)

Depo kökünde `render.yaml` (blueprint), `.python-version` ve `.gitignore`
vardır; `atlas-ai.json` depoya girmez. Anahtar havuzu ortam değişkeniyle verilir:

| Değişken | Değer |
| --- | --- |
| `ASSISTANT_TOKEN` | Uygulamadaki "API Token" ile aynı |
| `ATLAS_AI_KEYS` | `atlas-ai.json` içeriğinin aynısı (JSON metni) |
| `ASSISTANT_MODEL` | `lite` |
| `TTS_ENABLED` | `1` |
| `TTS_INLINE` | `1` |
| `TTS_ENGINE` | `gemini` (varsayılan; boş bırakılırsa da gemini) |
| `TTS_GEMINI_VOICE` | `Achernar` |
| `TTS_NEURAL_VOICE` | `tr-TR-EmelNeural` (yalnızca yedek) |
| `RATE_LIMIT_PER_MINUTE` | İstemci başına dakikalık istek sınırı (varsayılan `30`) |
| `ENABLE_DOCS` | `1` ise `/docs` açılır (varsayılan kapalı) |
| `ALLOW_OPEN_ACCESS` | Yalnızca yerel geliştirme: `1` ise token tanımsızken tokensız erişime izin verir |

Güvenlik: `ASSISTANT_TOKEN` tanımsızsa korumalı uçlar (`/v1/assistant`, `/v1/tts`,
`/v1/search`) 401 döner. `/health` yalnızca `status` ve `version` döndürür.
Model kuralları sunucuda sabittir; istekteki `system_directive` yok sayılır.

`ATLAS_AI_KEYS` tanımlıysa anahtar dosyası hiç okunmaz; soğutma durumu bellekte
tutulur (salt okunur dosya sisteminde de çalışır). Ücretsiz örnek 15 dakika
trafik olmazsa uyur ve yaklaşık bir dakikada uyanır; uyanık tutmak için `/health`
ucuna 10 dakikada bir istek atan ücretsiz bir izleyici yeterlidir.

## Hızlı kontrol

```bash
curl -s http://127.0.0.1:8000/health
curl -s -X POST http://127.0.0.1:8000/v1/assistant \
  -H 'Authorization: Bearer <token>' -H 'Content-Type: application/json' \
  -d '{"text":"IEC 60076-5 kısa devre dayanımı için tepe akım katsayısı nedir?","locale":"tr-TR"}'
curl -s -X POST http://127.0.0.1:8000/v1/assistant \
  -H 'Authorization: Bearer <token>' -H 'Content-Type: application/json' \
  -d '{"text":"1000 kVA 0.4 kV uk %6 kısa devre akımı kaç?"}'
curl -s -X POST http://127.0.0.1:8000/v1/tts \
  -H 'Authorization: Bearer <token>' -H 'Content-Type: application/json' \
  -d '{"text":"Dinliyorum."}'
curl -s -X POST http://127.0.0.1:8000/v1/search \
  -H 'Content-Type: application/json' -d '{"query":"IEC 60076-5 kısa devre","top_k":2}'
```

## Telefon ayarları

- **API Base URL:** `http://<sunucu-ip>:8000` (yerel ağ) ya da bulut adresi
  (`https://<servis>.onrender.com`)
- **API Token:** `ASSISTANT_TOKEN` ile aynı
- **RAG ucu:** boş bırakılabilir (backend kendi bilgi tabanını kullanır).
- Yerel ağda çalışıyorsa sunucu güvenlik duvarında 8000 portuna erişim verin.
