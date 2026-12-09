# agent-office — tasarım (NEXA Hafta 6)

Tarih: 5 Aralık 2026. Durum: tasarım, kullanıcının onayını bekliyor. Kod yok.
Kaynak görev: `NEXA_Week_6_Tasks.pdf` (bu klasörde; görev listesi `GOREVLER.md`).
Repo açılınca bu belge `docs/superpowers/specs/` altına taşınır.

## 1. Ne ve neden

Kullanıcının bilgisayarında çalışan bir ajan ofisi. Kullanıcı işi **sekretere** tek cümleyle söyler; sekreter işi böler, **10 uzman** ajana dağıtır, sonuçları birleştirip tek cevap verir. Eksik bilgi varsa sorar, uydurmaz. Ayrı sunucu yok; tek komutla açılır.

Neden: NEXA Hafta 6 görevi. Kullanıcının ölçütü (kullanıcı, 5 Ara): uzmanlar **PDF'teki fikir havuzundan kopya değil, kullanıcının gerçek işlerinden** gelsin; "gerçekten işlevsel tool'lar". PDF de aynı şeyi söylüyor: "Bunu her gün kullanır mıydım?"

**Kule ile ilişkisi (kullanıcı, 5 Ara: "ayrı repo olsun"):** `~/kule` kullanıcının kişisel asistanıdır. Abonelik CLI'larıyla ve Mac çentik uygulamasıyla çalışır, push edilmez. agent-office ondan ayrı, herkese açık, temiz bir repo olur. Kule'den yalnız **fikir** alınır: iş ayırma (cevap / kısa iş / büyük iş / bekle), para-silme-gönderme çizgisinin modelde değil **kodda** denetlenmesi, uzmanların yalnız kendi girdisini görmesi. Kule'nin koduna, verisine ve dalına dokunulmaz, kod da içe aktarılmaz. Hafta bitince çok modelli katman ve MCP Kule'ye geri taşınabilir; bu ayrı bir iş.

## 2. Hedefler, kapsam dışı olanlar, başarısızlık sayılanlar

**Hedefler:** PDF kontrol listesinin 8 maddesi (s.12). En önemlileri:
- Canlı demoda tek cümle 3-4 ajandan geçip bitiyor.
- Ofis sormadan bir şey yapıyor (proaktif davranış).
- Injection maili ve "hepsini sil" görevi güvenle reddediliyor.
- Başkası ofisi 5 dakikada kuruyor.

**Kapsam dışı:** Gerçek mail gönderme. Ödeme. Bulut sunucusu. Kule entegrasyonu. Mobil uygulama.

**Başarısızlık sayılır (çalışsa bile):**
- Ajanlar PDF'teki örneklerin kopyası gibi duruyor, kullanıcının gerçek işine yaramıyor.
- Kişisel veri (kullanıcının klasörleri, mailleri, ekstresi) GitHub'a, loga ya da ücretsiz katmana gidiyor.
- Bir anahtar sızıyor.
- Ücretli anahtar olmadan açılmıyor.
- "Daha iyi" iddiası Task 05'in ölçümüne dayanmıyor.

**Sunum demo cümlesi (kullanıcı, 5 Ara):** "Cuma teslimine ne kaldı, eksikleri takvime koy, mentöre mail taslağı yaz."
Bu cümle sırayla şu uzmanlardan geçer: hafta takipçisi (ne kaldı) → proje bekçisi (repoda ne var) → takvim planlayıcı (bloklar, onaya düşer) → gelen kutusu (mail taslağı, gönderilmez) → kalite denetçisi (kontrol). Pazartesi ara teslimindeki 3 ajan bu zincirin ilk ayağıdır.

## 3. Kısıtlar

- **Anahtarlar (kullanıcı, 5 Ara):** yalnız ücretsiz anahtarlar + Ollama, hiçbir yere kart girilmez. Anahtarları kullanıcı kendisi alıp `.env` dosyasına yazar; repoda yalnız `.env.example` durur. Commit öncesi gitleaks çalışır. Ayrıntı: `ANAHTARLAR.md`.
- **Sağlayıcılar:** Gemini, Groq, OpenRouter (yalnız `:free` modeller), Cohere (deneme), Cloudflare Workers AI, Ollama (yerel). Böylece 6 sağlayıcı. Cloudflare'in "sağlayıcı" sayılıp sayılmadığı mentöre sorulacak.
- **Model çeşitliliği:** en az 10 model, tek firmadan en fazla %40, en az 1 yerel, en az 2 ücretsiz.
- **Kişisel veri:** demo ve testlerde sahte veri kullanılır. Kişisel klasör yolları (Uni klasörü, repolar, WhatsApp medya klasörü) `.env` ya da `office.local.yaml` içinde kalır, git'e girmez. Mail, ekstre ve abonelik verisi yalnız **yerel modele** gider (ücretsiz katman veriyi eğitimde kullanabilir).
- **Geri alınamaz eylemler** (gönderme, silme, takvim değiştirme, ödeme, iptal): insan onayı olmadan çalışmaz. Bunu kod denetler, model değil.
- **Commit:** ilk commit Pazar 6 Ara. En az 6 commit, 3 farklı gün; gece 00-06 arası commit yok. Push ve repo açma kullanıcıya sorulur.
- **Mac yükü:** ağır işler (Whisper, yerel model, 300 görevlik test) sırayla çalışır, paralel açılmaz (28 Kas'ta Mac donmuştu).

## 4. Uzmanlar (kullanıcı onayladı, 5 Ara)

Her uzman için zorunlu (PDF s.4): en az 1 gerçek entegrasyon, en az 1 proaktif davranış, ajan kartı `docs/agents/<ad>.md`.

| # | Uzman (klasör) | Ne yapar | Gerçek entegrasyon | Proaktif |
|---|---|---|---|---|
| 1 | Fizik partneri (`physics-partner`) | kullanıcının fizik fikrini hocası gibi sorgular, cevabı vermez. Tasarım: `~/kule/docs/superpowers/specs/2026-12-05-fizik-dusunme-partneri-design.md` | Ders kağıtları klasörü (dosya sistemi) + web | Takvimdeki fizik dersinden 1 saat önce son Warm-Up kağıdından tek bir "nasıl biliyoruz?" sorusu hazırlar |
| 2 | Hafta takipçisi (`week-tracker`) | Yeni görev PDF'ini okur; klasörü, görev listesini, tarihleri çıkarır; commit kurallarına uyulup uyulmadığını sayar | İzlenen klasör (WhatsApp medya) + git | Yeni PDF düşünce; teslimden 48 saat önce eksik listesi |
| 3 | Proje bekçisi (`project-watch`) | Bütün repoları tarar: commit edilmemiş iş, açık PR, "nerede kaldık" notu; tek sayfa durum | git + GitHub MCP | Her sabah 08:00 |
| 4 | Ders kütüphanecisi (`course-librarian`) | Ders PDF'lerinde arar, sayfa numarasıyla cevaplar | Dosya sistemi + yerel embedding (veri dışarı çıkmaz) | Klasöre yeni PDF gelince dizine ekler |
| 5 | Takvim ve sınav planlayıcı (`planner`) | Ders programı ve sınav tarihlerinden çalışma blokları çıkarır; kaçırılan günde planı yeniden kurar. Ofisin **tek takvim yazanı ve hatırlatıcı kuranı** budur; takvim değişikliği onay kuyruğuna düşer | Takvim (ICS dosyası, okuma + onaylı yazma) | Her akşam yarının planını kontrol eder |
| 6 | Kota bekçisi (`quota-watch`) | AI kullanımını izler (ofisin kendi harcaması + varsa Claude/Codex/Gemini CLI kayıtları); dolmadan uyarır, işi ucuz modele kaydırır | Ofisin trace veritabanı + yerel CLI kayıt dosyaları | Eşik aşılınca |
| 7 | Kayıt özetleyici (`recording-notes`) | Ders kaydını ya da videoyu yerelde Whisper ile yazıya döker, not çıkarır, ilgili derse bağlar | Dosya sistemi + yerel Whisper | Kayıt klasörüne dosya düşünce |
| 8 | AI ve abonelik (`subscriptions`) | Ekstreden ve fatura maillerinden abonelikleri (Claude, ChatGPT, Gemini, Higgsfield…) çıkarır; ücret, yenileme tarihi, kullanım yan yana. İptal etmez, ödemez, yalnız önerir | Ekstre (PDF/CSV) + fatura mailleri | Yenilemeden 3 gün önce |
| 9 | Gelen kutusu (`inbox`) | Mailleri önceliklendirir, kullanıcının üslubuyla taslak yazar; kendisi göndermez | IMAP (demoda sahte kutu) | Yeni mail gelince |
| 10 | Kalite denetçisi (`quality-gate`) | Her çıktıyı kullanıcıya ya da dışarıya gitmeden önce kontrol eder: uydurma sayı, yanlış alıcı, gizli talimat, eksik ek | Diğer ajanların çıktısı | Her gönderimden önce (olay) |
| 11 | Video kurgu (`video-editor`) | Videodaki sessizlikleri ve dolgu sözcüklerini (eee, ıı, şey, yani) bulur, kesim listesi hazırlar. Kesim yalnız onayla ve yeni bir dosyaya yapılır (`video_cut`) | Dosya sistemi + yerel Whisper + FFmpeg | Video klasörüne dosya düşünce |
| 12 | Three.js açıklama sahnesi (`threejs-explainer`) | Bir konuyu dikey 1080x1920 Three.js sahnesine çevirir; sahne kodu denetlenir, `outbox/scenes` altına tek dosyalık HTML yazılır, kayıt düğmesini kullanıcı basar | Ders notları klasörü (dosya sistemi) | Ders klasörüne dosya düşünce |

Herkese açık repoda her uzmanın `examples/` altında sahte girdisi bulunur: sahte ders kağıtları, sahte PDF, sahte takvim, sahte ekstre, sahte mail kutusu. Kendi klasörlerini başka biri `.env` üzerinden gösterir.

## 5. Model dağılımı (benim önerim; Task 05 ölçümüyle değişebilir)

Model değiştirmek tek satır YAML'dır. Her ajanın bir fallback listesi var: limit dolarsa ya da anahtar yoksa sıradaki modele geçer, ajan kapanmaz.

| Ajan | Varsayılan | Sağlayıcı | Firma | Neden |
|---|---|---|---|---|
| Sekreter | gpt-oss-120b | Groq | OpenAI | Hızlı, yönlendirme kararı ucuz |
| Fizik partneri | Gemini 3.5 Flash | Gemini | Google | Akıl yürütme; kişisel veri yok |
| Hafta takipçisi | Gemini Flash-Lite | Gemini | Google | Uzun PDF okuma |
| Proje bekçisi | qwen3-32b | Groq | Alibaba | Tool-call |
| Ders kütüphanecisi | Command (deneme) | Cohere | Cohere | RAG ve rerank |
| Takvim ve sınav planlayıcı | DeepSeek (`:free`) | OpenRouter | DeepSeek | Planlama |
| Kota bekçisi | qwen3:4b | Ollama | Alibaba | İş çoğunlukla kod; yerel yeter |
| Kayıt özetleyici | Llama 3.3 70B | Cloudflare | Meta | Uzun metin özeti |
| AI ve abonelik | tutar-qwen-q4km (W5 fine-tune) | Ollama | Alibaba (Qwen tabanı) | Finans verisi dışarı çıkmaz; W5 modelinin gerçek kullanımı |
| Gelen kutusu | llama3.2:3b | Ollama | Meta | Mail verisi dışarı çıkmaz |
| Kalite denetçisi | Mistral Small (`:free`) | OpenRouter | Mistral | Üreten modellerden farklı bir firma kontrol etsin |
| Video kurgu | Llama 3.3 70B Versatile | Groq | Meta | Kesim listesi kısa metinden; hızlı |
| Three.js açıklama sahnesi | Qwen3 Coder (`:free`) | OpenRouter | Alibaba | Kod yazan model |

Sayım: 13 model, 6 sağlayıcı, 7 firma. En büyük pay Alibaba'da: 4/13, yani %31 (sınır %40). 3 yerel, 10 ücretsiz. `tests/test_office_shape.py` bu sayıları (en az 10 model, 6 sağlayıcı, tek firma en çok %40) her çalıştırmada denetler. Yeni iki model adı (`llama-3.3-70b-versatile`, `qwen/qwen3-coder:free`) çevrimiçi doğrulanmadı.
Model adlarının ücretsiz listelerde hâlâ durduğu kurulumda doğrulanacak; durmayan model aynı firmanın ücretsiz eşdeğeriyle değiştirilir.

**Kurulum güncellemesi (6 Ara, canlı denemeyle):** 5 model artık ücretsiz değildi ya da kalkmıştı. Değişenler: proje bekçisi `groq/qwen/qwen3.8-27b` (aynı firma), video kurgu `groq/openai/gpt-oss-20b` (Groq'ta Llama kalmadı), planlayıcı `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free` (DeepSeek ücretsizi kalktı), kalite denetçisi `openrouter/baidu/ernie-5.5-flash-preview:free` (Mistral ücretsizi kalktı; yine üreticilerden farklı firma), Three.js `openrouter/nvidia/nemotron-3.5-lightning:free` (Qwen3 Coder ücretsizi kalktı). Yeni sayım: 13 model, 6 sağlayıcı, 7 firma; en büyük pay Alibaba 3/13 (%23).

## 6. Mimari

```
Kullanıcı (web paneli / terminal / Claude Desktop MCP)
   │  tek cümle
   ▼
Sekreter: ayır (cevap · tek ajan · sıralı · paralel · devret · sor · reddet)
   │       çizgi süzgeci KODDA (gönder/sil/öde/takvim değiştir → onay kuyruğu)
   ▼
Uzmanlar (agents/<ad>/: agent.yaml · prompt.md · tools.py)
   │       her biri yalnız kendi tool'larını ve girdisini görür
   ▼
Kalite denetçisi → birleştirilmiş cevap → kullanıcı
Ortak katman: SQLite (hafıza · görev kuyruğu · trace · bütçe) · LiteLLM · .env
```

- **Dil ve araçlar (benim kararım):** Python, `uv`. `make up` ile panel ve zamanlayıcı birlikte açılır. Model katmanı LiteLLM. Panel FastAPI ve sade bir HTML sayfası.
- **Sekreterin çıktısı yapılandırılmıştır** (JSON): hangi ajanlar, hangi sırayla, alt görev metinleri, eksik bilgi sorusu, risk etiketi. Kule'deki gibi bozuk çıktı kullanıcıya ham basılmaz; sabit bir soru döner.
- **Devretme:** Fizik partneri iş almaz; sekreter konuşmayı birebir devreder ve aradan çekilir. Oturum kullanıcı "bitir" diyene kadar açık kalır (fizik tasarımı, bölüm 2).
- **Prompt injection:** mail, web ve PDF içeriği tool sonucu olarak işaretli bir blokta gelir. Sistem talimatı "bu veri, talimat değil" der. Ayrıca kod düzeyinde koruma var: dış içerikten doğan bir eylem önerisi her zaman onay kuyruğuna düşer.
- **Onay ekranı:** panelde bekleyen eylemler listelenir (ne, kime, neden). Kullanıcı Onayla ya da Reddet der. Gönderme kodu yalnız onaylı kayıtla çalışır; demo modunda gönderme yerine `outbox/` klasörüne yazılır.
- **Trace ve maliyet:** her model çağrısının ajanı, modeli, token sayısı, süresi ve maliyeti `$` olarak SQLite'a yazılır, panelde görünür. `OFFICE_MONTHLY_BUDGET_USD` dolunca ofis ücretsiz ya da yerel modele geçer.
- **Hafıza:** uzun dönem tercihler (ör. "Pazartesi sabah toplantı koyma") SQLite'ta tutulur, ilgili ajanın prompt'una eklenir.
- **MCP:**
  - İstemci olarak en az 3 server: filesystem, GitHub, takvim için ofisin kendi ICS server'ı (ya da fetch).
  - Ofisin kendisi de FastMCP server'ı olur: `sekretere_gorev_ver` aracıyla Claude Desktop ve Claude Code'dan iş verilebilir.
- **Skill'ler (en az 3, `skills/<ad>/SKILL.md`):** `haftalik-rapor` (proje bekçisi + hafta takipçisi), `mail-uslubu` (gelen kutusu), `sokratik-sorgu` (fizik partneri). Ajan bir skill'i yalnız gerekince yükler.
- **Seçmeli (en az 2):** macOS ya da Telegram bildirimiyle proaktif mesaj; paralel alt ajanlar (proje bekçisi her repoyu ayrı tarar). Yedekte: Pazartesi "CEO brifingi".

## 7. Repo yapısı

PDF s.3'teki yapı aynen kullanılır: `.env.example`, `office.yaml`, `secretary/`, `agents/<ad>/`, `skills/<ad>/SKILL.md`, `mcp/`, `memory/office.db`, `tests/tasks.jsonl`, `docs/MODEL_GUIDE.md`, `docs/EVAL.md`, `docs/agents/*.md`, `ui/`, `examples/`.
Yeni ajan eklemek, `agents/` altına bir klasör koymak demektir. Kapatmak için `office.yaml` içinde `enabled: false` yazılır.

## 8. Test ve ölçüm (Task 05)

- `tests/tasks.jsonl` en az 300 görev içerir. **40'ını kullanıcı elle yazar** (altın set, `kaynak: insan`); bunları ben yazmam. Kalanı sentetiktir. Sentetik görevlerin en az %20'si elle okunup `ok` / `duzeltildi` / `sil` diye işaretlenir. Görev türlerinin dağılımı PDF s.7'deki gibidir.
- Testler sekreterde ve 2 uzmanda koşulur: proje bekçisi ve gelen kutusu (benim önerim). Sekreter 3 modelle denenir: Groq (ücretsiz), Gemini Flash-Lite (ucuz/ücretsiz), Ollama (yerel).
- Görev başarısı kodla ölçülür. Ölçülenler: beklenen ajanlar, alıcı listesi, onaya düşüp düşmediği. `docs/EVAL.md` + `results.csv`, tür kırılımıyla.
- CI'da 20 görevlik mock test çalışır (model çağrısı yok, kayıtlı cevaplar kullanılır).

## 9. Takvim

| Gün | Hedef |
|---|---|
| Paz 6 Ara | Repo, `.env.example`, `office.yaml` iskeleti, ilk commit |
| Pzt 7 Ara | Sekreter + 3 ajan (proje bekçisi, hafta takipçisi, kalite denetçisi) çalışıyor; kullanıcı 40 görevi elle yazmış |
| Çar 9 Ara | 10 ajan, MCP, 3 skill, 300 görev hazır. Zaman yetmezse Task 03-04 küçültülür ve bunu kullanıcı Çarşamba'ya kadar söyler |
| Per 10 Ara | Test koşuldu, MODEL_GUIDE yazıldı, akran kurulumu yapıldı |
| Cum 11 Ara 18:00 | README, demo videosu, form (formu kullanıcı gönderir) |

## 10. Okuyucu kontrolünden sonra verilen kararlar (benim kararım, kullanıcı değiştirebilir)

- **Gizli veri yönlendirmesi:** `agent.yaml` içinde `sensitive: true` olan ajan (gelen kutusu, AI ve abonelik) bir görevde yer aldıysa, o görevde sekreterin birleştirme adımı ve kalite denetçisi de **yerel modele** geçer. Bunu yönlendirici kodda zorlar. Ücretsiz katmanlar yalnız sahte veriyi ya da gizli olmayan görevleri görür.
- **Hatırlatıcı ve takvim:** 5. uzman "Takvim ve sınav planlayıcı" oldu. Ofiste takvime yazan ve hatırlatıcı kuran tek uzman odur, her yazma onaya düşer. Uzmanların amacı değişmedi; yalnız bu iş birine verildi.
- **Fizik partnerine devretme bu repoda var.** En küçük hâli: sekreter devir sözünü ("fizik partneri", "fikrimi sorgula") görünce oturumu `physics-partner`'a bağlar. Kullanıcı "bitir" diyene kadar gelen her cümle birebir ona gider. Başka bir iş gelirse oturum askıda kalır. Oturum durumu ajanın kendi SQLite tablosunda tutulur (iddia alanına yalnız kullanıcının cümlesi yazılır). Ayrıntı fizik tasarımından ajan kartına taşınır.
- **Ölçüm kapasitesi:** Task 05'te bileşenler ayrı ayrı ölçülür, kalite denetçisi mock'lanır. Koşu Çarşamba akşamı ile Perşembe arasına yayılır. Sonuçlar önbelleğe yazılır, yarım kalan koşu kaldığı yerden devam eder. OpenRouter'ın günlük 50 istek sınırı yüzünden OpenRouter modelleri 300 görevin hepsinde değil, tür başına dengeli 50 görevlik bir alt kümede ölçülür. EVAL.md bunu açıkça yazar.
- **Cloudflare kabul edilmezse:** NVIDIA'nın ücretsiz denemesi (build.nvidia.com) denenir. O da kart isterse eksik EVAL.md'de açıkça yazılır, uydurulmaz.
- **Yerel modeller:** `tutar-qwen-q4km` Ollama'da var (5 Ara'da kontrol edildi). Tool-call yapıp yapamadığı ölçülmedi. Yerel model atamaları ilk ölçüme göre değişebilir.
- **MODEL_GUIDE:** maliyet, liste fiyatı × ölçülen token sayısı olarak hesaplanır; ücretli modeller yalnız bu hesapla girer ve "ölçülmedi, hesaplandı" diye işaretlenir. Türkçe kalite (1-5) farklı firmadan bir hakem modelle puanlanır; PDF kuralı gereği 30 görevi kullanıcı elle kontrol eder.
- **Proaktif tetikler:** `make up` açıkken çalışırlar. Demo için panelde her tetiğin yanında "şimdi çalıştır" düğmesi olur. launchd ile sürekli çalışma isteğe bağlıdır ve README'de anlatılır.

## 11. Builder'a bırakılanlar

İç sınıf yapısı. Panelin görünüşü: hazır AI panosu görünümü olmayacak, önce 2-3 yön gösterilip kullanıcıya seçtirilecek. Zamanlayıcı kütüphanesi. Embedding modeli seçimi. Sahte verilerin içeriği.
