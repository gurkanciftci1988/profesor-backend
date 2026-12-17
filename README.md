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
   doğrulanmış referansı olan ya da sorusunda teknik terim geçen) hem `reply_text`
   hem `speak_text` sonunda kapanış notuyla biter: "İlgili madde: … Bu maddeyi
   incelemenizi öneriyorum.", madde doğrulanamadıysa "İlgili standart: …. Madde
   numarası bilgi tabanında doğrulanamadı; bu standardın ilgili maddesini
   incelemenizi öneriyorum.", referans yoksa "Bu soru için doğrulanmış bir standart
   maddesi bulunamadı; kaynağı kendiniz incelemenizi öneriyorum." Gündelik sohbete
   not eklenmez.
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

### Madde numarası nasıl eklenir

Bilgi tabanında bugün madde numarası yoktur; bu yüzden yanıtlar standart adını
verir, madde numarasını uydurmaz. Doğrulanmış madde numaraları eklendiğinde
sistem kendiliğinden "İlgili madde: IEC 60076-1 / Madde 11.2" biçimine geçer:
ilgili kayda `clauses` alanı ekleyin, ör. `"clauses": ["Madde 11.2 — kısa devre
testi"]`. `kb.clauses_of()` yalnızca bu alandaki maddeleri doğrulanmış sayar.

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
