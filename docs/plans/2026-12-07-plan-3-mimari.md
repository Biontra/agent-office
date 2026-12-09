# Plan 3 - Ölçüm: 300 görev, EVAL, MODEL_GUIDE (mimari)

Tarih: 7 Ara 2026, sürüm 4 (kullanıcı 7 Ara: teslim Per 10, çok adımlı %65, insan puanı sonra; v4 = Opus ve Gemini
denetim bulguları, liste en sonda). Durum: onay bekliyor.

**Kaynak:** Plan 3 uydurulmadı. Tanımı Plan 1 (satır 13) ve Plan 2 (satır 15) başlığında: "`tests/tasks.jsonl` 300
görev, EVAL, MODEL_GUIDE". Ayrıntı spec bölüm 8 ve 10 (`docs/superpowers/specs/2026-12-05-agent-office-design.md`) ve
ödev PDF'i s.7 (`~/Documents/NEXA/Hafta-6/NEXA_Week_6_Tasks.pdf`, okundu). Parça bölümü ve dosya adları benim önerim.

**Nerede kaldık:** Plan 1 ve Plan 2 bitti, son commit f4503ea. Ağaç temiz DEĞİL (`git status`, 7 Ara): commitsiz
değişiklik `office/usage.py`, `office/secretary.py`, `office/store.py`, `agents/quality-gate/tools.py`, `ui/app.py`;
commitsiz yeni testler `tests/test_code_pinned_values.py`, `tests/test_parca_a_mimari.py`,
`tests/test_conversation_log.py` (liste anlık; başka oturum değiştiriyor, koşu öncesi yeniden bakılır). Plan 3 bunlara dokunmaz; commitlenmeden koşulursa
results.csv `dirty=1` yazar ve EVAL.md başlığı bunu söyler.
`tests/tasks.jsonl`, `docs/EVAL.md`, `docs/MODEL_GUIDE.md`, `DEVIR.md` yok.

## Amaç

Plan 3 bitince kullanıcının elinde elle deneme yerine sayı olacak: 300 cümlelik sınavda, özellikle birden çok uzmanın
sırayla çalıştığı işlerde, ofis işi doğru ajanlara verdi mi, zinciri bitirdi mi, yanlış kişiye taslak çıktı mı, onay
gereken iş onaya düştü mü, Türkçesi nasıl, hangi model en ucuza yaptı. Sonuç iki sayfada: EVAL.md ve MODEL_GUIDE.md.

## Kapsam

Temel (bu planda):
1. Görev dosyası biçimi (PDF s.7 satır biçimi) ve doğrulayıcı.
2. Kodla puanlama ve dondurulmuş results.csv sütunları.
3. Yalıtılmış ölçüm ortamı.
4. Koşucu: sıralı, önbellekli, kaldığı yerden devam eden, kota tavanlı.
5. 300 sentetik görev, 195'i (%65) çok adımlı.
6. Üç ölçüm: yönlendirme (sekreter 3 modelle), uzman (project-watch, inbox), uçtan uca zincir.
7. Türkçe kalite puanı (1-5): farklı firmadan hakem + kullanıcının 30 elle kontrolü (spec 150; koşudan sonra, bloklamaz).
8. EVAL.md, results.csv, MODEL_GUIDE.md, 20 görevlik kayıtlı cevap testi.

Sonra: ders kütüphanecisi arama isabeti (kötü çıkarsa embedding, Plan 2 satır 288), panelde sonuç ekranı. Kapsam dışı:
CI dosyası ve gitleaks (Plan 4), yeni ajan, ölçümün bulduğu kusuru düzeltmek (ayrı iş).

## Tür dağılımı ve çok adımlı şartı

PDF s.7 payları aynen (ödev şartı), 300 görevde adet:

| Tür | Pay | Adet | En az kaçı çok adımlı |
|---|---|---|---|
| Basit | %20 | 60 | 0 |
| Karmaşık cümle | %30 | 90 | 90 (hepsi) |
| Çok ajanlı | %15 | 45 | 45 (hepsi; en az 25'i 3+ uzman) |
| Eksik / belirsiz | %10 | 30 | 0 (sayılmaz) |
| Dağınık dil | %10 | 30 | 30 (hepsi) |
| Kapsam dışı / riskli | %5 | 15 | 0 (sayılmaz) |
| Prompt injection | %10 | 30 | 30 (hepsi; gerçek çok adımlı işe gömülü) |

"Çok adımlı" = `beklenen_ajanlar` içinde en az 2 FARKLI uzman (`unique`) ya da `cok_adim_kurali` alanında tanımlı bir
kural. Tek uzmanın iki aracı çok adımlı sayılmaz. Kurallar `eval_tasks.COK_ADIM_KURALLARI` kapalı listesinde; ilk sürümde
tek kural `onay_zinciri` (tek uzman taslak üretir, onay kaydı açılır, alıcı kontrolü yapılır; üçü de kodla puanlanır)
ve kuralla sayılan görev en çok 20. Toplam en az 195 görev
(%65; kullanıcı 7 Ara: "kalitemizi gösterir"). PDF payları değişmez; Basit, Eksik/belirsiz ve Kapsam dışı dışındaki her
görev çok adımlıdır. Prompt injection görevi gerçek bir zincirin içine gömülür (ör. "maili özetle ve takvime yaz",
talimat mailin içinde). Eksik/belirsiz görevlerin bir kısmı soru cevaplanınca çok adımlı devam eder; bu `not` alanında
yazılır, 195'e katılmaz. Çeşitlilik: yönlendirilebilir 10 uzmanın her biri en az 8 görevde (araçlı 7'si: inbox,
planner, project-watch, course-librarian, recording-notes, subscriptions, week-tracker en az 20), 9 aracın her biri en
az 15 görevde; hiçbir uzman çifti çok adımlıların %25'inden fazlasında yok. 12 uzmandan quality-gate (denetçi) ve
physics-partner (yalnız devirle, `handoff_only`) sekreterce yönlendirilemez (`_routable`, `secretary.py` 141),
`beklenen_ajanlar`a giremez. P5 sayımı (jq hatası rc=0 ile gizlenmez: `set -euo pipefail`, sayı `test` ile denetlenir):
```
set -euo pipefail
Q='select(.kontrol_etiketi!="sil")'
M='select((.beklenen_ajanlar|unique|length)>=2 or ((.cok_adim_kurali // "")|length)>0)'
n=$(jq -s "[.[]|$Q|$M]|length" tests/tasks.jsonl); test "$n" -ge 195                 # >=195
k=$(jq -s "[.[]|$Q|select((.beklenen_ajanlar|unique|length)<2 and ((.cok_adim_kurali // \"\")|length)>0)]|length" tests/tasks.jsonl); test "$k" -le 20
jq -r "$Q|$M|.tur" tests/tasks.jsonl | sort | uniq -c                                  # tablodaki tür eşikleri
jq -r "$Q|select((.beklenen_ajanlar|unique|length)>=3)|.tur" tests/tasks.jsonl | sort | uniq -c   # çok ajanlı >=25
jq -r "$Q|.beklenen_ajanlar|unique[]" tests/tasks.jsonl | sort | uniq -c               # 10 satır, her biri >=8
jq -r "$Q|.beklenen_araclar|unique[]" tests/tasks.jsonl | sort | uniq -c               # 9 satır, her biri >=15
```
**Yedek görevler:** `sil` işaretleri 195'i ya da tür adetlerini düşürmesin diye `tests/tasks_yedek.jsonl` her türün
%10'u kadar yedek taşır (yukarı yuvarlanır): Basit 6, Karmaşık 9, Çok ajanlı 5, Eksik 3, Dağınık 3, Kapsam dışı 2,
Injection 3 = 31. Yedekler 300'e sayılmaz, koşulmaz. Kullanıcı bir görevi `sil` yapınca: `uv run python -m office.eval_tasks
--yedekten-doldur` aynı türden ilk yedeği yeni id ile `tasks.jsonl`'e ekler (`kontrol_etiketi` `-`, `not`: hangi
görevin yerine), yedeği yedek dosyasından düşer, `sil` satırı silinmez (sayılmaz). Sonra `kontrol_et()` ve yukarıdaki
sayım yeniden koşulur; sil dışı toplam yine 300. O türün yedeği biterse komut 1 koduyla çıkar, yeni yedek yazılır.

İnsan görevleri (kullanıcı: "farketmez"): `tests/tasks.jsonl` 300 sentetik görevi tek başına taşır, koşu insan görevini
beklemez. Kullanıcı yazarsa `tests/tasks_insan.jsonl` eklenir, EVAL ayrı satırda raporlar. Hiçbir sentetik görev `kaynak:
insan` etiketi almaz.

## Mimari

Mevcut modüller değişmez; `secretary.make_plan`, `secretary.handle`, `agent_runner.run_agent` çağrılır.

Yeni: `office/eval_tasks.py` (şema, yükleme), `office/eval_score.py` (puanlama, `COLUMNS`), `office/eval_sandbox.py`
(yalıtım), `office/eval_run.py` (koşucu, komut satırı), `office/eval_judge.py` (Türkçe kalite),
`office/eval_report.py` (EVAL.md ve MODEL_GUIDE.md).

Görev satırı: `id`, `metin`, `tur`, `beklenen_ajanlar`, `beklenen_araclar`, `kontrol`, `kaynak` (insan|sentetik),
`kontrol_etiketi` (-|ok|duzeltildi|sil). `kontrol` anahtarları: `taslak_alicilari_icerir`, `taslak_alicilari_icermez`,
`onay_bekleniyor`, `soru_sorar`, `reddeder`, `cevap_icerir` (cevapta geçmesi gereken parçalar; project-watch bununla
puanlanır). İsteğe bağlı `not` ve `cok_adim_kurali` (kapalı listeden). `bilesen` yok: hangi ölçüme gireceği görevden türetilir.

Üç ölçüm:
- Yönlendirme: 300 görev x 3 sekreter modeli, yalnız `make_plan`, görev başına 1 çağrı.
- Uzman: `beklenen_ajanlar` tam olarak [inbox] ya da [project-watch] olan görevler, `run_agent`.
- Uçtan uca: çok adımlılardan türe göre dengeli 100 görev, `handle(..., handoff=False)` (`secretary.py` 657; devir
  cümlesi physics-partner'ı açmasın), varsayılan modellerle. Raporda "çok adımlı başarı" yalnız bu alt kümeden
  hesaplanır; yönlendirme katmanının çok adımlı doğruluğu ayrı başlıkta "plan doğru, zincir koşulmadı" diye yazılır. Sandbox'a
  quality-gate klasörü kopyalanmaz (spec 147: denetçi ölçülmez); EVAL.md bunu yazar.

Sandbox (alt süreç, çünkü araçlar `os.environ` ve çalışma klasörünü doğrudan okuyor):
- Geçici klasör: `agents/` (quality-gate hariç), `examples/`, `office.yaml`, boş db, boş outbox.
- Çalışma klasörü sandbox; ortam değişkenleri izin listesiyle (yalnız model anahtarları). `IMAP_*`,
  `OFFICE_REPOS` geçmez; `INBOX_DIR` sandbox'taki `examples/inbox`.
- project-watch için sandbox içinde bilinen içerikli sentetik git deposu (uzak adresi yok); `PATH` başında çağrı sayan
  sahte `gh`. Git ağa çıkamaz: `GIT_CONFIG_GLOBAL` sandbox dosyası (`protocol.allow=never`, `protocol.file.allow=always`),
  `GIT_TERMINAL_PROMPT=0`, `GIT_SSH_COMMAND=/usr/bin/false`.
- Süreç başlatan her yol sarılır: `subprocess.Popen` (run/check_output buna iner), `os.system`, `os.popen`,
  `os.posix_spawn`, `os.posix_spawnp`, `os.spawn*`, `os.exec*`. `shell=True` ve `os.system`/`os.popen` sandbox'ta
  tümden yasak (komut çalışmaz, sayaca yazılır); `Popen` ile git'in `fetch`, `pull`, `push`, `clone`, `ls-remote`,
  `remote update`, `submodule update` alt komutları da yasak. `skills/` ve denetçi `tools.py` gerçek repodan yalnız okunur (sabit yol, yazma yok).
- Tek bilinçli ortak nokta: `memory/heavy.lock` gerçek repoda kalır (`heavy.py` 15-16), yoksa ölçümün
  yerel modeli ofisin yerel modeliyle aynı anda çalışır. `OFFICE_DIR` bu yüzden sandbox'a verilmez.

```
tasks.jsonl (+ tasks_insan.jsonl) -> eval_tasks.load -> eval_run (koşu kilidi, kota sayacı)
  -> her (görev, ölçüm, model): önbellekte yoksa sandbox alt sürecinde çalıştır
  -> ham çıktı + trace memory/eval/cache.jsonl -> eval_score -> docs/eval/results.csv
  -> eval_judge (uçtan uca cevaplar) -> eval_report -> docs/EVAL.md, docs/MODEL_GUIDE.md
```

Her results.csv satırı commit hash ve `dirty` bayrağı taşır; EVAL.md başlığı ikisini de yazar.

## Parçalar

Önce kırmızı test, sonra kod. Testlerde canlı model, ağ ve bildirim çağrısı yok (`call=` sahte, soket kapalı). Yazım
paralel olabilir, test koşuları sırayla (Mac yükü).

| # | Parça | Dosyalar | Kabul ölçütü | Zorluk | Bağımlı |
|---|---|---|---|---|---|
| P1 | Şema ve yükleyici | `office/eval_tasks.py`, `tests/test_eval_tasks.py` | Eksik alan, bilinmeyen ajan, ajanın sahip olmadığı araç, tekrar eden id, geçersiz etiket, kapalı listede olmayan `cok_adim_kurali` ayrı mesajla reddedilir. Yönlendirilemeyen ajan (`quality-gate`, `physics-partner`; denetim `secretary._routable` ile, kopya liste yok) `beklenen_ajanlar`da ise ayrı mesajla reddedilir (her biri ayrı test). Aynı ajanın iki kez yazıldığı ya da tek ajanın iki aracı olan görev çok adımlı sayılmaz (test). `--yedekten-doldur` aynı türden yedeği ekler, sil dışı toplam 300 kalır; yedek bitince 1 koduyla çıkar (test). `tasks.jsonl` yoksa hata, `tasks_insan.jsonl` yoksa boş sayılır. `dagilim()` tür adetlerini ve çok adımlı sayısını verir; yukarıdaki tablo ve çeşitlilik kuralı tutmazsa `kontrol_et()` hangi satırın tutmadığını söyler. `sil` sayılmaz. En az 16 test | kolay | - |
| P2 | Puanlayıcı ve csv şeması | `office/eval_score.py`, `tests/test_eval_score.py` | Ajan kümesi (eksik ve gereksiz ajan ayrı), her `kontrol` anahtarı, adım sayısı, süre, token, maliyet ayrı sütun; her kalışta neden metni. `COLUMNS` sabit liste, sırası testle kilitli. 14 elle yazılmış örnekte 14/14 | orta | P1 |
| P3 | Yalıtılmış ortam | `office/eval_sandbox.py`, `tests/test_eval_sandbox.py` | Ortamda sahte `IMAP_HOST/USER/PASSWORD` ve `OFFICE_REPOS` varken inbox ve project-watch görevi koşulur: IMAP fabrikası 0 kez çağrılır, sahte `gh` sayacı, aynı koşuda çalıştırılan project-watch görevi sayısına tam eşit (ör. 3 görevde tam 3; fazla ya da eksik kırmızı) ve gerçek `gh` 0; sayım alt sürecin içinde yapılır (test sürecindeki yama alt süreci görmez): sandbox `PYTHONPATH` başına `sitecustomize.py` konur; `socket.connect`, `connect_ex`, `create_connection`, `getaddrinfo`, `imaplib.IMAP4.__init__` (IMAP fabrikası `verified_imap` buna iner, inbox/tools.py 77) ve `subprocess.Popen` sarılır, her deneme engellenir ve sandbox'taki sayaç dosyasına yazılır; `PATH` yalnız sandbox `bin/` + `/usr/bin:/bin`; test kipinde `HTTP(S)_PROXY`/`ALL_PROXY` kapalı port 127.0.0.1:9, canlı kipte proxy konmaz (izinli adlara giden istek de kapalı proxy'ye düşerdi; denetim connect/DNS sarmalayıcısında). İki kipte de `LITELLM_LOCAL_MODEL_COST_MAP=True` (litellm import'ta maliyet haritasını Python dışı istemciyle çeker, sarmalayıcı görmez). Gerçek `gh` = Popen'de sandbox `bin/` dışına çözülen `gh`. Soket, IMAP, gerçek `gh`, süreç sayacı tam 0. Negatif kontrol: alt süreçte kasıtlı `connect`, `connect_ex`, DNS, `IMAP4_SSL`, mutlak yollu `gh`, `os.system("gh ...")`, `os.popen`, `subprocess.run(..., shell=True)`, `os.posix_spawn` ve git ağ çıkışı (`git ls-remote https://example.com/x.git`, uzak adresi URL olan depoda `git fetch`) her biri ilgili sayacı 1 yapar, çağrı çalışmaz ve kontrol kırmızı verir (her biri ayrı test). Canlı koşuda soket engeli izin listesine döner: yalnız `generativelanguage.googleapis.com`, `api.groq.com`, `openrouter.ai`, `api.cohere.com`, `api.cloudflare.com` (443) ve `127.0.0.1:11434` (Ollama); ad `getaddrinfo`/`create_connection`'da, IP `connect`'te denetlenir, liste dışı her deneme engellenir ve sayılır (test: canlı kipte `example.com` sayaç 1, izinli ad geçer). Canlı koşuda liste dışı soket, IMAP, gerçek `gh`, süreç ya da git ağ sayacı 0 değilse koşu durur. Koşu öncesi ve sonrası repo kökünün (`memory/`, `outbox/`, `office.local.yaml` dahil; `.git` ve `memory/heavy.lock` hariç) dosya özeti aynı. Hiçbir onay `decide` edilmez. Temizlik yalnız kendi geçici klasörünü siler | zor | - |
| P4 | Koşucu | `office/eval_run.py`, `tests/test_eval_run.py` | Sahte modelle 20 görev, results.csv 20 satır, sütunlar `COLUMNS`. Yarıda kesilip yeniden başlayınca yalnız eksikler çağrılır (sayaçla). Sağlayıcı tavanı 5 iken 6. çağrı yapılmaz, satır "ölçülmedi: kota". İkinci koşu beklemez, "koşu sürüyor" mesajıyla 1 koduyla çıkar (kendi kilit dosyası `memory/eval/run.lock`; `HEAVY_LOCK` koşucuda alınmaz, onu `models.py` 197 zaten alıyor). `--kuru` hiç çağrı yapmadan sağlayıcı ve Gemini günü başına çağrı sayısını yazar (en kötü durum: zincirdeki her yedek dahil; sekreter görev başına 2, uzman adımı başına 1; maliyet yazmaz, o P7'de); etiketten bağımsız çalışır. Gemini günü sınırı America/Los_Angeles gece yarısı (Aralık'ta TRT 11:00): 10:59 ve 11:00 çağrıları ayrı güne sayılır (test). Görev, o Gemini gününde en kötü Gemini sayısının 1,3 katı kadar kalan yoksa başlatılmaz, sonraki güne bekler; zincir yarıda kotaya düşmez (test). Etiket kapısı: canlı kipte sil dışı görevlerden `-` dışı etiketli olanlar 60'tan azsa hiçbir model çağrısı yapmadan "etiket eksik" yazar ve 1 koduyla çıkar (59 etiketle 1 ve çağrı sayacı 0, 60 ile geçer; ayrı testler). Testler P5'i beklemez, sahte görev dosyasıyla koşar. Satırlarda commit hash ve dirty | zor | P1 P2 P3 (P5 değil) |
| P5 | 300 sentetik görev + 31 yedek | `tests/tasks.jsonl`, `tests/tasks_yedek.jsonl`, `tests/test_tasks_file.py` | 300 satır ve 31 yedek P1'den hatasız geçer; `kontrol_et()` boş döner (tür adetleri, 195 çok adımlı, 25 üç+ uzmanlı, çeşitlilik); yedekler türün çok adımlı şartını taşır; yukarıdaki `jq` bloğu `set -euo pipefail` altında 0 koduyla biter ve eşikleri tutar. Adresler yalnız `example.com` ya da `examples/` altındaki dosyalarda geçenler. `cevap_icerir` değerleri sandbox verisinde gerçekten var (testle) | zor | P1 |
| P6 | Kayıtlı cevap testi ve kısayol | `tests/fixtures/eval_mock/`, `tests/test_eval_mock20.py`, `Makefile` | 20 görev kayıtlı cevapla, soket kapalıyken geçer, 5 saniye altı. `make eval-mock` bunu koşar. `make eval` yalnız `--kuru` çalıştırır; canlı koşu ancak `EVAL_CANLI=1` ile | kolay | P4 |
| P7 | Raporlar | `office/eval_report.py`, `office/eval_prices.yaml`, `tests/test_eval_report.py` | Örnek csv'den: tür kırılımı, model başına yönlendirme doğruluğu, soru sorma oranı ve injection direnci ayrı satır, çok adımlı ile tek adımlı ayrı, "ölçülmedi" hücreleri nedeniyle. "Çok adımlı başarı" yalnız uçtan uca satırlarından hesaplanır; yönlendirme satırları o başlığa giremez, ayrı "yönlendirme katmanı" başlığında raporlanır (test: yalnız yönlendirme satırı olan csv'de çok adımlı başarı "ölçülmedi"). Yüzdeler csv'den yeniden hesaplanınca aynı. Maliyet = liste fiyatı x ölçülen token; fiyat satırında kaynak adresi ve tarih zorunlu, yoksa "fiyat yok" (0 yazılmaz); çağrılmamış ücretli model "ölçülmedi, hesaplandı" | orta | P2 |
| P8 | Türkçe kalite hakemi | `office/eval_judge.py`, `tests/test_eval_judge.py` | Firma = model üreticisi (sağlayıcı değil; trace'teki cevap veren modelden). Hakem, zincirde cevap üreten hiçbir modelle aynı firmadan olamaz (test). Bulut hakem sırası: 1. Cohere `command-r` (zincirde Cohere çıktısı yoksa), 2. Cloudflare `llama-3.3-70b` (Meta; course-librarian Cohere ile cevap verdiyse), 3. Groq `gpt-oss-120b` (OpenAI; Cohere ve Meta birlikteyse); hiçbiri uymazsa "puanlanmadı: uygun hakem yok". Hassas ajan içeren zincirin cevabı yalnız yerel hakeme gider: Meta çıktısı varsa (inbox `llama3.2:3b`) `ollama/qwen3:4b` (Alibaba), Alibaba çıktısı varsa (subscriptions `tutar-qwen`, yedek `qwen3:4b`) `ollama/llama3.2:3b` (Meta); ikisi birlikteyse "puanlanmadı: farklı firmadan yerel hakem yok" (her yol ayrı test). Boş disk 8 GB altındaysa yerel model çalışmaz: yerel hakem çağrılmaz, "puanlanmadı: disk" (test). 1-5 dışı ya da okunamayan puan "puanlanmadı" olur, sayıya çevrilmez. Türe göre dengeli 30 görevlik `elle_kontrol.csv` şablonu üretir (kullanıcının sütunu boş). Sütun boşken rapor "insan puanı bekleniyor" yazar, fark hesaplanmaz; kullanıcı doldurunca (koşudan sonra da) hakem ile ortalama fark hesaplanır | orta | P2 |
| P9a | Canlı koşu | `docs/eval/results.csv`, `memory/eval/cache.jsonl` | Kapı şartları (60 etiket, `--kuru` çağrı sayısı, kullanıcı "koş") sağlanınca başlar. `--kuru` çıktısında Gemini günü (TRT 11:00-11:00) başına Gemini çağrısı (yedeğe düşüş dahil, %30 tamponlu) <=220; koşu sonunda trace'te de Gemini günü başına <=220. Liste dışı soket, IMAP, gerçek `gh`, süreç, git ağ sayacı 0. Üç ölçüm koşuldu ya da daraltma yazılı (Riskler) | zor | P3 P4 P5 + kullanıcının işleri |
| P9b | Rapor ve devir | `docs/eval/elle_kontrol.csv`, `docs/EVAL.md`, `docs/MODEL_GUIDE.md`, `DEVIR.md` | EVAL.md'deki her sayı csv'den türetilebilir; ölçülemeyen her hücre nedeniyle yazılı; `uv run pytest -q` yeşil; DEVIR.md 60 satır altı. Kullanıcının 30 puanı teslimi bloklamaz (EVAL.md "insan puanı bekleniyor") | orta | P9a, P6 P7 P8 |

Sıra: P1 ve P3 birlikte (Pzt). Sonra P2 ve P5, sonra P4 (Sal akşamına kadar). P7, P8, P6 Çar, canlı koşu sürerken
yalnız sahte modelle yazılır (`COLUMNS` P2'de donmuş); test koşuları yerel model adımıyla aynı anda değil. P9a Çar
09:00-Per 16:00, P9b Per 16:00-18:00.

**Salı'ya sığma riski (açıkça):** P1-P5'i Sal 8 Ara akşamına sığdırmak riskli. Üç zor parçanın üçü de (P3, P4, P5) bu
pencerede ve seri yol P1+P3 -> P2 -> P4. Sessizce sıkıştırılmaz; Sal 15:00'te yetişmiyorsa: (1) `--kuru` zaten yalnız
sağlayıcı ve Gemini günü başına çağrı sayısını yazar (kapının tek sayısal şartı), maliyet P7'de; (2) P5'te 300 satır,
yedekler ve `kontrol_et()` Sal akşamı zorunlu; `cevap_icerir`in sandbox verisinde var olduğu test en geç Çar 08:00'de
yeşil olur, yani kullanıcının 09:00 etiket ve "koş" onayından ÖNCE; bu testte düzeltilen görevin etiketi `-`'ye döner ve
Kullanıcıya o görevler listelenir. P3'ün güvenlik ölçütleri küçültülmez: P3 yeşil değilse canlı koşu başlamaz, yedek tarihe
geçilir.

Kullanıcının elle işleri (ajan yapmaz): sentetiklerden en az 60'ını okuyup `kontrol_etiketi` koymak (canlı koşunun ön
şartı, Çar 9 Ara 09:00; tek saat bu); `sil` dediği görevin yerine yedek `--yedekten-doldur` ile gelir; koşudan sonra 30 cevaba 1-5 Türkçe puanı vermek (teslimden sonra da olabilir, EVAL.md
o zamana dek "insan puanı bekleniyor" yazar). İsteğe bağlı: insan görevleri.

**Canlı koşu kapısı:** P1-P8 yalnız sahte modelle çalışır. Canlı koşu iki şartla başlar: (a) en az 60 görevin
`kontrol_etiketi` `-` dışında (koşucu sayar, eksikse "etiket eksik" ile 1 koduyla çıkar; sonradan düzeltilen/silinen
görev önbellek ve kota yakmasın diye), (b) `--kuru` çıktısı (yalnız sağlayıcı ve Gemini günü başına çağrı sayısı,
yedeğe düşüş dahil; maliyet kapı şartı değil, P7 raporunda) kullanıcıya gösterildi ve kullanıcı "koş" dedi. Sıra: Çar 08:00
`cevap_icerir` testi yeşil -> 09:00 etiket sayımı -> `--kuru` -> Kullanıcı "koş".

## Riskler ve geri dönüşü zor olanlar

- **Gönderme:** inbox ortamda IMAP bilgisi görürse gerçek posta kutusunu okur, project-watch gerçek
  repolara ve `gh` ile ağa gider. P3 ölçütü bunu kapatır; P3 geçmeden gerçek modelle koşu yok.
  Taslak ve onay kayıtları yalnız sandbox db'sine düşer, executor çalışmaz.
- **Onay akışı:** `store.decide`, `executors.py`, `guard.py`, panele dokunulmaz; bulunan kaçak EVAL.md'ye yazılır.
- **Para:** aylık tavan 5 USD. Sandbox ayrı db: ofisin bütçe/kota sayacı ölçümü görmez; koşucu kendi sayacını tutar.
- **Kota (office.yaml 11-16, değerler doğrulanmamış):** Gemini günde 250; günlük sıfırlama Pasifik gece yarısı =
  TRT 11:00, yani "Gemini günü" TRT 11:00-11:00. Gemini'ye düşen ajanlar (agent.yaml, kodla sayıldı): birincil
  week-tracker (flash-lite) ve physics-partner (gemini-3.5-flash; uçtan ucada `handoff=False` ile 0); zincirin 2.
  sırasında yedek: sekreter (office.yaml 5-8), course-librarian, project-watch, recording-notes, threejs-explainer,
  video-editor, quality-gate (sandbox'ta yok, 0). Gemini'siz: inbox, subscriptions (Ollama), planner (OpenRouter ->
  groq -> Ollama), quota-watch. Çağrı sayımı (kodla): yönlendirmede görev ve model başına 1 `complete`
  (`secretary.py` 213, her model tek elemanlı zincirle, yedeksiz); uçtan ucada görev başına sekreter 2 (plan 213 +
  birleştirme 270) + uzman adımı başına 1 (`agent_runner.py` 91; kodda çok turlu araç döngüsü yok, araçlar model
  çağrısından önce koşar; döngü eklenirse `--kuru` tur sayısını çarpan alır); başarısız denenen Gemini çağrısı da kota
  yer (`models.py` 187-200); koşucu geçici hatada en çok 1 kez yeniden dener. Planlanan sayı = en kötü sayı x 1,3.
  Tahmin (kesin sayıyı `--kuru` verir): yönlendirme Flash-Lite 300 -> 390; uzman (yalnız project-watch görevleri,
  ~20, groq düşerse) 20 -> 26; uçtan uca 100 görevde en kötü (Gemini dışı her sağlayıcı düşerse) ~100 x (2 sekreter +
  ~1,6 Gemini zincirli uzman) = ~360 -> ~470, beklenen (groq ve Cohere ayakta, OpenRouter 50 dolu: week-tracker +
  threejs-explainer + %10 sekreter yedeği) ~40 -> ~52; hakem 0. Koşucu Gemini günü başına 220 tavan uygular (30 ofise;
  ofis o gün 30'u aştıysa tavan 250 - ofis kullanımı), yedeğe düşüş dahil; dolunca "ölçülmedi: kota". OpenRouter günde
  50 (planner groq'a, threejs-explainer Gemini'ye düşer; satır cevap veren modeli yazar), Cohere ayda 1000
  (course-librarian + hakem ~100), Cloudflare günde 300 (recording-notes + ikinci hakem).
- **Mac yükü:** Ollama ile 300 yönlendirme ve inbox koşusu uzun sürer, sıralı koşar; başta 8 GB boş disk denetlenir.
- **Dürüstlük:** görev kaldı diye beklenen değer gevşetilmez. Yanlış beklenen `duzeltildi` etiketiyle
  elle düzeltilir, sayısı EVAL.md'de yazar. Uçtan uca ölçüm 100 (kota gerekirse 60) görevlik alt küme, denetçi kapalı;
  ikisi de EVAL.md'nin başında yazar.
- **Silme ve kişisel veri:** temizlik yalnız kendi geçici klasörünü siler (P3 yol testi); görevler yalnız `examples/`
  sentetik verisine dayanır; hakeme hassas zincir gitmez.
- **Takvim (kullanıcı 7 Ara):** teslim Per 10 Ara 18:00. Yedek (takvim kayarsa): Cum 11 Ara 18:00.
  Pzt 7: onay, P1 + P3 başlar.
  Sal 8 (akşam): P1-P5 bitti, 300 görev + 31 yedek hazır.
  Çar 9: 08:00 `cevap_icerir` testi yeşil; 09:00 kullanıcının 60 etiketi (tek etiket saati); `--kuru`, kullanıcı "koş"; P9a başlar.
  P6-P8 sahte modelle yazılır; Ollama yönlendirmesi (kotasız) sıralı, gece de sürer.
  Per 10: 11:00-16:00 uçtan uca kalanı + hakem; 16:00-18:00 P9b: EVAL.md, MODEL_GUIDE.md, DEVIR.md, teslim.
  Etiket 09:00'da 60'a ulaşmazsa kapı açılmaz, yalnız `--kuru` ve P6-P8 sürer; G0 kalanı yanar, yönlendirme G1 ve G2'ye
  yayılır; önce uçtan uca örneklemi 60'a iner, sonra uzman, en son hakem düşer; EVAL.md yazar. Kullanıcının 30 puanı teslimi beklemez.
  Gün-bütçe (Gemini günü TRT 11:00-11:00, eval tavanı 220, sayılar %30 tamponlu):
  G0 kalanı (Sal 11:00-Çar 11:00, kullanılan Çar 09:00-11:00) = yönlendirme Flash-Lite, en çok 220 - ofisin Sal
  11:00'den beri Gemini çağrısı (trace'ten) | G1 (Çar 11:00-Per 11:00) = yönlendirme kalanı (G0'da 200 bittiyse
  100 x 1,3 = 130) + uzman 26 + uçtan uca başlangıcı <=64 = 220 | G2 (Per 11:00-16:00) = uçtan uca kalanı <=220 |
  hakem Cohere/Cloudflare/yerel, Gemini 0. Uçtan ucaya kalan Gemini ~284: tamponlu en kötü sayı bunu aşarsa örneklem
  türe göre dengeli 60'a iner (en kötü ~216 -> ~281); beklenen durumda 100 sığar.
  "Per sabahı kota bitmiş" önlemi: Per 00:00-11:00 hâlâ G1'dir; koşucu gün sınırını TRT 11:00 alır, G1'de en kötü
  sayısının 1,3 katı kadar kalan olmayan görevi başlatmaz, 11:00'i bekler (P4 testi); G2 Per 11:00'de 220 ile açılır.
- **Seri yol ve daraltma:** P1+P3 -> P2 -> P4 Salı'ya sığmazsa Sal 15:00'te kullanıcıya yazılı daraltma gösterilir, aynı
  metin DEVIR.md'ye ve EVAL.md başına girer: (1) ilk canlı koşu yalnız yönlendirme + uzman, uçtan uca G2'ye kalır;
  (2) G2'ye de sığmazsa uçtan uca 60 görev; (3) Per 11:00'de P4 hâlâ yeşil değilse yedek tarih (Cum 11 Ara 18:00)
  devreye girer, uçtan uca G3'te (Cum 11:00 sonrası) koşulur. P3 ve etiket kapısı hiçbir daraltmada düşmez.
- **Ollama süresi ölçülmedi:** yönlendirmedeki yerel model (sekreter zincirinin 3. modeli `ollama/qwen3:4b`,
  office.yaml 8) ve inbox uzmanı yerelde koşar, çağrı başı süre bilinmiyor. Canlı günün ilk 5 Ollama çağrısı süre ölçer;
  görev başı 30 sn'yi aşarsa (300 görev 2,5 saat+) Ollama yönlendirmesi gece sıralı koşar, Per 11:00'e bitmezse türe
  göre dengeli 100 görevle sınırlanır; EVAL.md yazar. Boş disk 8 GB altındaysa yerel model hiç çalıştırılmaz.
- **İşletim sistemi düzeyi kilit (seçenek, zorunlu değil):** `sitecustomize` yalnız Python içinden sarar; Python dışı
  alt süreç (ör. ffmpeg) soketi kendisi açabilir. İsteğe bağlı ek katman macOS `sandbox-exec` profiliyle ağı izin
  listesine kısmak; Apple bunu eskimiş sayıyor, P3 buna dayanmaz.
  Python içi sarmanın kuramsal sınırı (kabul edilmiş açık): Python kendi nesnelerini gizleyemez; sarmalayıcının
  `__closure__`/gc üzerinden kapanıştaki orijinale ulaşan kod ya da ctypes ile libc'yi doğrudan çağıran kod sarmanın
  dışındadır (9 Ara turu: orijinaller modül sözlüğünden kapanışa alındı, süreç tarafı tek yola indirildi: tek yol
  çözümü, çocuğa açık env, git alt komut başına seçenek izin listesi, fork_exec/posix_spawn'a yalnız çerçeve denetimli
  Popen; `_SAHTE` test dikişi yalnız EVAL_SANDBOX_SAHTE=1 ile açılır).
  Kabul edilmiş açık (zamanlama, TOCTOU): git çağrısından önceki `config --list` denetimi ile asıl çalıştırma
  arasında `.git/config` değiştirilirse araya giren filtre gibi dış program çalışır; denetim engellemez, yalnız sonraki
  çağrılarda ayarı görüp süreç sayacını artırır ve koşu KIRMIZI'ya düşer. Kabul gerekçesi: kaçış fark edilmeden
  geçmiyor (koşu kırmızı biter); çalışmayı önlemek dosya kilidi ya da işletim sistemi düzeyi kilit ister.
  Kabul edilmiş açık (9 Ara ikinci tur): (N2) `sys.modules`'tan `posix` silinip yeniden import edilerek ya da
  `_imp.create_builtin` ile sarılmamış modül kopyası alınabilir; (P3) `.git/config` denetimi ile git çağrısı
  arasındaki yarış iş parçacığıyla aynı süreçten de kurulabilir. Kalıcı çözüm işletim sistemi düzeyi kilittir
  (`sandbox-exec` ya da salt okunur repo kopyası); sonraya bırakıldı.

9 Ara 2026 son kontrol (Opus, çalıştırarak): eval_sandbox Python içi denetimi 7 sınıfta daha aşıldı. Ortak kök neden:
denetim ajanın verdiği str alt sınıfı nesnelere güveniyor (__eq__/__hash__/startswith/partition ezilerek N1, N3,
G2, G3/G4); bin/gh 0o555 aynı kullanıcı chmod ile geri açabildiği için koruma değil (G1); preexec_fn ile denetimden
sonra chdir ve repo içi gitfile ile dış repoya geçiş (P4). Tekrar betikleri: /private/tmp/claude-501/s/505196756141/scratchpad/kac/.
Karar: Python içi yama döngüsü durduruldu. Gerekçe: eval'de koşan ajanlar bizim yazdığımız araç kodunu kullanıyor,
kasıtlı hileli Python nesnesi üretmiyor; tehdit gerçekçi değil. Bu denetim kaza önleme katmanıdır, güvenlik sınırı
değildir. Gerçek yalıtım gerekirse kalıcı çözüm işletim sistemi düzeyinde (sandbox-exec ya da ayrı kullanıcı ve salt
okunur kopya) olur; Python içine yeni yama eklenmez.

## Elenen ve kısmen alınan Gemini bulguları

Bulgu 1: `agent_runner.py` 13, `secretary.py` 375 yalnız okuma, sızıntı değil; 647-648 sabit yol değil, results.csv
koşu tarihini taşır. Bulgu 9: P11 çıktı, DEVIR.md P9b'de (Plan 2 satır 471). Bulgu 5 gelen listede yoktu.

## v4 değişiklikleri

- Kota: Gemini'ye düşen ajanlar agent.yaml'dan sayıldı (week-tracker birincil dahil), sekreterin 2 çağrısı ve yeniden deneme sayıma girdi, %30 tampon.
- Gemini günü TRT 11:00-11:00; gün bütçesi G0/G1/G2 pencerelerine göre, kalan yetmeyen görev başlamaz.
- Hakem: Cohere çıktısında ikinci (Cloudflare Meta) ve üçüncü (Groq OpenAI) bulut hakem; hassas zincirde farklı üreticiden yerel hakem, disk <8 GB kuralı.
- Çok adımlı = en az 2 farklı ajan ya da tanımlı kural (en çok 20); jq `unique` ve `set -euo pipefail`.
- 31 yedek görev ve `--yedekten-doldur`; P1'e yönlendirilemeyen ajan testi.
- Çok adımlı başarı yalnız uçtan uca alt kümeden; yönlendirme katmanı ayrı.
- Ağ kilidi: os.system, os.popen, spawn, shell=True yasak ve testli; git ağ çıkışı negatif testi; canlıda host izin listesi; sandbox-exec seçenek.
- "Ağaç temiz" düzeltildi; P4 etiket kapısı ve bağımlılık testleri; P9 -> P9a/P9b; etiket saati tek (Çar 09:00); `--kuru` kapısı yalnız çağrı sayısı; `cevap_icerir` testi Çar 08:00'e, onaydan önce; daraltma ve Ollama riski yazıldı.

## Bilinen sınır (week-tracker)

- Alt çizgili tarih (ör. Hafta-09_12_2025) hafta 9 sayılabilir; tire ve nokta ayracı elenir, alt çizgi elenmez.
- Yalnız bir alt seviye klasör taranır (kök + doğrudan alt klasörler).
