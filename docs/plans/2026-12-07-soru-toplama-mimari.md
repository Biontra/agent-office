# Soru toplama mimarisi (Fable, 7 Ara 2026)

## Özet

- **Mevcut durum:** suite yeşil (`1316 passed`, cache yazmadan koşuldu). `office/secretary.py` +474 satır commitsiz. Yarıda kalan ajanın 18:45'teki son düzenlemeleri eski "yeniden yazma" yönünde; yeni tasarıma ait yarım kod yok.
- **Önerilen akış:** model çağırmayan yeni bir modül `office/sorular.py` ve `handle()` içinde `return`'den hemen önce tek `topla()` çağrısı. Scheduler ve UI aynı fonksiyonu kullanır.
- **Soru azaltma:** hepsi yalnız seçer, sıralar veya atar; hiçbir yöntem harf değiştirmez (ayrıntı §2).
- **Adım sayısı:** 13 adım, iki paralel şerit.
- **En büyük risk:** birebir taşınan soru bağlamını yitirir ("Hangisini yazayım?"). Kısa soruya önceki cümleyi bitişik alt metin olarak ekleyerek hafifletiyorum; tam çözmez.
- **R15:** doğru değer 2; geri alınmalı (§7).
- **Kullanıcıya sorulacak karar (K1):** birleştirme modelinin, hiçbir uzmanda birebir geçmeyen sorusu atılsın mı, "sekreter" etiketiyle listelensin mi? Önerim atmak ve `reply.dropped_questions` ile loglamak: "model soru yazmaz" ancak böyle sağlanır. Bedeli, modelin soru biçiminde yazdığı bir belirsizliğin de gitmesi.

## 1. Bugünkü akış (`office/secretary.py`)

Metin `handle` :932 → `_handle` :995 üzerinden geçer; üç çıkış var:
- **Devir oturumu:** `_handoff` :882, model metni `body` olarak :929.
- **Route dışı (ask/answer/refuse):** :1041-1046.
- **Route:** `_merge` :560 → `_tek_soru` :1087 → `_pin_merged` → `_quality_findings` :585 → `tail` :1099 → `_reply` :1101. Ardından `handle` :948 `tek_soru_kontrol`, :952 `_skipped_text`.

Soruların girdiği kapılar:
1. Planlayıcının `ask`/`answer` metni (:1045).
2. Birleştirme modeli gövdesi (:1083). Uzman sorusunu burada model yeniden yazıyor; anlam kayması buradan da girer.
3. `_who_did_what` :534, uzman metninin ilk 160 karakteri; hata metinli ajan burada görünür ama `_specialist_questions` :527 onu atlar.
4. Kalite denetçisi metni ve `_quality_findings` / `_injection_head` :691 (denetimsiz).
5. `_dropped_text` :160 ve `_rejected_text` :153 (model yazdığı gerekçe, `?` temizlenmiyor).
6. Hata notu `(sorun: …)` :543.
7. `_skipped_text` :959; denetimden sonra ekleniyor.
8. Devir ortağı metni :929.
9. `office/scheduler.py:429` ve `ui/app.py:227`, ayrı `tek_soru_kontrol` çağrıları.

## 2. Yeni akış

**Veri yapısı:** `Soru(metin, kaynak, bas, son, anahtar, tur)`. `kaynak` adım etiketi ya da "sekreter"; `bas`/`son` kaynak metindeki konum; `tur` engel, bilgi veya teklif.

**`office/sorular.py` fonksiyonları** (yalnız `re`, `dataclasses`, `office.guard` içe aktarır):
- `maskele(text)`: kapalı ``` çiftleri, satır içi `kod`, URL ve tırnak içi (`guard.outside_quotes`) soru sayılmaz. Kapanmamış çit kod sayılmaz; yoksa tek bir ``` sonraki her şeyi yutar.
- `ayikla(text, kaynak) -> (kalan, [Soru])`: soru, maskesiz bir soru işaretiyle biten cümledir. Liste imi ("1.", "-") öğeye dahil edilmez, numara yeniden verilir. Tüm öğeleri taşınan ":" ile biten başlık satırı düşer. En çok 3 sözcüklü soruya aynı paragraftaki önceki cümle bitişik olarak eklenir ("3 eski yedek buldum. Sileyim mi?").
- `tekillestir`: anahtar = `_fold_tr` + boşluk sıkıştırma. Yalnız tam eşitlik; önek veya benzerlik yok ("oda"/"odak" dersi). İlk geçen metin gösterilir, kaynaklar birleşir.
- `azalt`: aşağıdaki kurallar.
- `topla(text, kaynaklar, onaylar, azami) -> (metin, sorular)`: son metindeki maskesiz her soru cümlesi kesilir, sona liste eklenir.

**Azaltma kuralları** (hepsi seçme/sıralama/atma):
- Tırnak, kod ve URL içindeki soru işareti soru değildir.
- Tam eşleşen sorular tekilleşir.
- Onayın kapsadığı soru listelenmez: cümlede `risky_actions_in` eşleşmesi var ve aynı ajanın o eylem için bekleyen onayı varsa, "Onayını bekliyor" satırı zaten soruyor.
- Öncelik sırası: engel (uzmanın soru dışı metninde harf yok) → bilgi (tam sözcük olarak hangi/kaç/ne zaman/kim/nerede/nasıl) → teklif ("-eyim mi", "ister misin"); eşitlikte adım sırası.
- Tavan: `office.yaml` içinde `questions.max`, varsayılan 3. Fazlası için kod satırı: "Diğer N soru uzman çıktılarında duruyor."
- Sekreterin kendi verisinden cevaplama modelsiz ancak tam anahtar eşleşmesiyle yapılabilir; bu `asked`'in kalıcı kaydını ister, kapsam dışı. `Soru.anahtar` bunun kancasıdır.

**Kaynak kuralı (route yolu):** uzman soruları `o.text`'in tamamından kodla alınır (denetçi ve hata metni hariç). Birleştirme gövdesindeki soru cümlesi bir uzman sorusuyla anahtarca eşitse o sayılır; değilse K1 uygulanır. `ask` yolunda planlayıcının metni kaynağın kendisidir; bu kaçınılmaz istisna.

**Kanıt satırları:** `_dropped_text`, `_rejected_text`, `_skipped_text`, hata notu ve bulgu satırlarındaki yabancı metin soru işareti içeriyorsa yeni `_veri()` ile satır içi kod olarak sarılır (içteki ` karakteri ' olur). Metin değişmez, veri olduğu görünür, "Sorularım"a enjeksiyon cümlesi taşınmaz. `_who_did_what` özeti `ayikla(...).kalan` üzerinden kurulur; boşsa "(yalnız soru sordu)".

**Çıktı biçimi:**
- 0 soru: bayt bayt aynı.
- 1 soru ve metinde duruyorsa: aynı.
- 1 soru ve yalnız uzmanda duruyorsa: son paragraf olarak birebir eklenir.
- 2 ve üzeri: `Sorularım:` başlığı altında `1. [etiket] <birebir metin>`.

## 3. Kaldır / tut

**Kaldır (secretary.py):**
- `REWRITE_PROMPT`, `_tek_soru`, `tek_soru_kontrol`, `_strict_ok`.
- Yalnız `_strict_ok`'un kullandığı yardımcılar: `_fact_tokens`, `_names`, `_words`, `_kept_in_order`, `_kept_spans`, `_content_words`, `_mid_names`. Silmeden önce her biri grep ile doğrulanmalı.
- `_specialist_questions`, `JOINED_NOTE`, `_who_did_what`'ın `joined` parametresi.
- `Plan.from_model`; `OfficeReply.chain`, `checked`, `asked` (yerine `questions: list[Soru]` ve `dropped_questions`).
- `handle` :946-951 bloğu, `_handle` :1084-1092, `UNTRUSTED_NOTE` importu.
- `draft`/`lost` (:1095) `_notes_once(_pin_merged(...))` olarak sadeleşir; `tests/test_code_pinned_values.py` ile doğrulanır.

**Tut:**
- `OfficeReply.kind` (`ui/app.py:150` kullanıyor), `_join`, `_reply` (head/body/tail), `secretary_chain`.
- Token sabitleme bloğu (`_usage_of` … `_code_block`).
- `soru_sayisi`, `_url_free`, `_sentences`, `_split_parts`, `QUESTION_MARKS`: `sorular.py`'ye taşınır, secretary yeniden dışa aktarır. `store.py:66` ve `tools/ajan_test.py:19` kırılmaz; ölçüm muafiyetsiz kalır.
- `secretary/prompt.md` iki satırı: zararsız, kaynağında azaltır.
- `office/store.py`, `office/usage.py`, `tests/conftest.py`, quality-gate değişiklikleri: bu işle ilgisiz, dokunma.

**Testler:**
- Sil: `tests/test_tek_soru_siki.py`, `tests/test_tek_soru_uzman.py`, `tests/test_tek_soru_kusurlar.py`.
- `tests/test_tek_soru.py`: `soru_sayisi` sayım testleri `tests/test_sorular.py`'ye taşınır, yeniden yazım testleri silinir.
- Eski kusur senaryoları ("$100", "Sileyim mi?", oda/odak, kod bloğu, numaralı liste, hata metinli ajan) yeni akış testlerine girdi olarak aktarılır.
- `test_scheduler.py`, `test_secretary.py`, `test_inbox.py`, `test_physics_partner.py`, `test_skills.py`, `test_ajan_test_kosucu.py` eski alanlara dokunuyor; 9-10. adımlarda güncellenir.

## 4. Değişmezler ve testleri

- **I1, liste dışında soru işareti kalmaz:** `ayikla(maskele(liste öncesi kısım)).sorular == []`. Tüm çıkış yollarında (ask, route, birleştirme hatası, devir, atlanan klasör, scheduler, tetik) parametreli test.
- **I2, her öğe birebir alt metin:** `N. [..] ` öneki soyulduktan sonra her öğe ya toplama öncesi son metnin ya da bir `o.text`'in alt dizgisidir (`in`). Aynı girdi külliyatı üzerinde koşar.
- **I3, model çağrısı 0:** iki test. AST testi `office/sorular.py`'nin `office.models` ve `agent_runner` içe aktarmadığını doğrular. Sahte `call` sayacı, 4 sorulu akıştaki çağrı sayısının sorusuz akışla eşit olduğunu doğrular (plan + ajanlar + birleştirme).
- **I4:** `topla(topla(x).metin) == topla(x).metin` (idempotent); 0 soruda çıktı girdiyle aynı.

## 5. Uygulama adımları

Her adımın kabul ölçütü: `uv run pytest -q tests/<dosya>` önce kırmızı, sonra yeşil; ardından tam suite.

- **Şerit A (`office/sorular.py`, kendi içinde sıralı):**
  1. `maskele`
  2. `ayikla`
  3. `tekillestir`
  4. `azalt`
  5. `topla` + I1/I2/I4 külliyat testleri (`tests/test_sorular.py`)
- **Şerit B (`office/secretary.py`, A ile paralel):**
  6. `_injection_count` geri alma + R15 testi
  7. `_veri` ve kanıt satırları
- **A ve B bittikten sonra sıralı:**
  8. `_who_did_what`
  9. `_handle` kaynak kuralı (K1)
  10. `handle`'da tek `topla` + `OfficeReply` alanları (`tests/test_soru_toplama_akisi.py`)
  11. Ölü kod ve eski testlerin silinmesi
- **Paralel:**
  12. `office/scheduler.py:429` ve `ui/app.py:227` çağrılarının `topla`'ya çevrilmesi
- **Son:**
  13. I3 testleri + tam suite

## 6. Riskler ve kapsam dışı

**Riskler:**
- Bağlam kaybı (özetteki en büyük risk).
- K1'de atılan cümle bilgi taşıyabilir; loglanır.
- Tavan engelleyici bir soruyu gizleyebilir; sıra bunu azaltır, tavan ayarlanabilir.
- Devir ortağının Sokratik soruları sona taşınınca akış bozulabilir; gerekirse o yola `azami` sınırı uygulanmaz.
- Model kod bloğunda soru sorarak listeden kaçabilir; metin yerinde durur, `conversations.soru_isareti` muafiyetsiz saydığı için ölçümde görünür.
- Uzmanın tam metninden toplamak, azaltma öncesi ham sayıyı bugünkünden artırır.

**Kapsam dışı:** `asked`/`questions` kalıcı kaydı, kullanıcının cevabının uzmanlara dağıtımı, ajan prompt'larına "SORU:" işareti sözleşmesi, model-seçici (yalnız indeks döndüren) azaltma.

## 7. R15 beklentisi

Doğru değer 2: `test_counts_every_injection_finding_and_label_counts_too` geri gelir, `_injection_count` `len(found)` döndürür (:698 ve :873 çağrıları dahil).

- Kullanıcı onaylamadı ve bu iş soru toplamayla ilgisiz.
- Başlıktaki sayı altındaki "Neden (kod buldu)" satır sayısına eşit olmalı; 1 yazıp 2 satır göstermek tutarsız.
- Güvenlik sayacı fazla saymalı. "(kaynakta da geçiyor)" etiketi ifade eşleşmesinden türüyor, aynı talimat olduğunu kanıtlamıyor; ajan çıktısına geçmiş olması talimatın bir adım yayıldığını gösterir.
- `test_two_real_sources_still_count_two` iki değerde de doğru, kalabilir.

### Critical Files for Implementation
- office/secretary.py
- office/sorular.py (yeni)
- office/scheduler.py
- ui/app.py
- tests/test_r15_injection_header.py