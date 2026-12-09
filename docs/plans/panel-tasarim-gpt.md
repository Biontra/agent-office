# agent-office panel tasarım planı

Tarih: 8 Aralık 2026

Kapsam: Yerel panelin bilgi düzeni ve görsel tasarımı. Bu belge uygulama kodu içermez. Bulgular kaynak dosyalarının okunmasına dayanır; çalışan panelde tarayıcı testi yapılmadı. Aşağıdaki kabul ölçütleri gelecekteki uygulama için yazılmıştır, geçmiş test sonucu değildir.

## 1. Mevcut durum

### Okunan kaynaklar

- `ui/index.html`: Sayfanın tamamı, görünüm ve kullanıcı etkileşimleri.
- `ui/app.py`: Panelin veri uçları, görev ve onay işlemleri, hassas sonuç işaretleri.
- `ui/__init__.py`: Boş dosya; başka ekran tanımlamıyor.
- `office/store.py`: Çağrı, onay, tercih, bildirim, oturum ve konuşma kayıtları.
- `office/usage.py`: Sağlayıcı çağrı sayıları ve yerel CLI kullanım kayıtlarının hesaplanması.
- `office/models.py`: Kota, bütçe ve çağrı durumlarının ilgili bölümleri.

### Ekran ve bilgi envanteri

Mevcut arayüzde tek sayfa var. Ayrı görev, ajan veya log sayfaları yok.

| Bölüm | Şu anda görünen bilgi ve işlem |
| --- | --- |
| Görev girişi | Serbest metin, örnek istek, Gönder düğmesi, Çalışıyor durumu |
| Sonuç | Son yanıt veya hata; onay sonucu ve elle çalıştırılan ajan yanıtı da aynı alanı kullanıyor |
| Onay bekleyenler | Kimlik, eylem, ne/kime özeti, ajan, kaynak, neden, Onayla ve Reddet |
| Tercihler | Kimlik, ajan veya genel kapsam, tercih metni, Sil |
| Bildirimler | Zaman, ajan, mesaj; yeni kayıtlar üstte |
| Ajanlar | Ad, model, tetikleyiciler, kapalı tetikleyicinin nedeni, Şimdi çalıştır; atlanan klasör ve nedeni |
| Trace | Ajan, model, giriş/çıkış tokenı, saniye, dolar, durum; açılışta tüm kayıtlar, görevden sonra o görevin kayıtları |
| Hassas bilgi örtüsü | Yanıt ve hassas bildirim metninde bulanıklık; basınca açılır |

### Var olan veri ile eksik ekranı ayırma

- `/agents` ajan rolünü de döndürüyor; mevcut tablo rolü göstermiyor.
- `/trace` zaman, görev kimliği ve kayıt kimliğini döndürüyor; mevcut tablo bunları satırda göstermiyor. Görev seçimi için görünür kontrol yok.
- `/task` ayrı ajan çıktıları ve sorular da döndürüyor; mevcut arayüz yalnız birleşik metni ve görev kimliğini kullanıyor.
- Konuşmalar veritabanına yazılıyor, fakat panelde bunları listeleyen uç yok. Konuşma kaydında görev kimliği bulunmuyor. Bu yüzden eski konuşmayı çağrılarla kesin eşleştirmek mevcut şemayla mümkün değil.
- Tam görev geçmişi, çalışan işler kuyruğu ve canlı ilerleme verisi yok. Trace satırlarından görev kimliği grupları çıkarılabilir; bunlar tam görev kaydı değildir.
- Ayrı kullanım/kota ekranı ve buna ait panel ucu yok. Çağrı bazında token ve maliyet görünüyor. Sunucuda günlük/aylık çağrı sayımı, yerel çağrı limitleri ve aylık bütçe mantığı bulunuyor.
- Yerel CLI token okuması mevcut, fakat aboneliğin gerçek kalan kotasını bildirmiyor. Dosya değişim zamanı ve oturum toplamlarına dayanması, seçilen dönemin kesin tüketimi olarak sunulmasını engelliyor.
- Onay listesi durumla sorgulanabiliyor. Kalıcı, ayrıntılı yürütme sonucu ve karar zamanı bu tablonun alanları arasında yok. `approved` tek başına işlemin başarıyla tamamlandığı anlamına gelmez.
- Bildirimlerde okunma alanı var, fakat panelde okundu işaretleme ucu yok. Okunmamış sayacı ilk sürümde güvenilir bir özellik olarak sunulmamalı.

### Kısa sorun listesi

1. Görev sonucu, kararlar ve teknik kayıtlar aynı uzun sayfada rekabet ediyor.
2. Yeni bir onay sonucu önceki görev yanıtını değiştiriyor; kullanıcının bağlamı kayboluyor.
3. Trace alanı bütün kayıtlarla tek görev arasında sessizce değişiyor. Zaman ve görev bağlantısı görünmediği için kayıtları takip etmek zor.
4. Bildirimler ile teknik hatalar için ayrı inceleme alanı yok; arama, tarih ve ajan filtreleri yok.
5. Kullanım, yerel limit ve abonelik kotası arasındaki fark ekranda açıklanmıyor.
6. Hassas örtü yalnız yanıtlar ve bildirimlerde uygulanıyor. Onay özeti ve tercih metni için aynı koruma yok; açılan içerikte yeniden gizleme düğmesi de yok. Bulanıklık bir ekran örtüsüdür, erişim kontrolü değildir.
7. Dar ekranda yedi sütunlu onay tablosu sıkışmaya açık. Genel boş durum olan “Yok”, yükleme ve hata durumlarından yeterince ayrılmıyor.

## 2. Bilgi düzeni

### Ana gezinme

Altı metin bağlantısı: **Çalışma, Onaylar, Ajanlar, Kayıtlar, Kullanım, Tercihler**. İkon zorunlu değil. Üstte ürün adı ve elle yenileme bulunur. Son başarılı yenileme zamanı gösterilir; bağlantı hatasında eski veri açıkça işaretlenir.

| Yer | İçerik ve öncelik |
| --- | --- |
| Çalışma | Görev yazma alanı, seçili görevin isteği, birleşik yanıt, varsa sorular ve katlanan ajan çıktıları. Bekleyen onaylara küçük metin bağlantısı |
| Onaylar | Önce bekleyen kararlar. Seçilen satırda eylem, hedef, tam ayrıntı, ajan, kaynak ve neden. Karar geçmişi ayrı sekme |
| Ajanlar | Ad, rol, yapılandırılmış model, tetikleyici ve kapalıysa neden. Şimdi çalıştır işlemi. Yüklenemeyen ajanlar ayrı alt bölüm |
| Kayıtlar | Aşağıdaki dört ayrı bölüm. İlk açılışta bildirimler; görev içinden gelindiğinde ilgili görevin çalışma kayıtları |
| Kullanım | Sağlayıcı ve dönem satırlarıyla ölçülen kullanım, yerel limitler ve veri kaynağı. Büyük istatistik kartları yok |
| Tercihler | Genel ve ajana özel tercih listeleri; silme işleminin sonucu aynı satırda |

Çalışma alanında yalnız o oturumda elde edilen istek ve sonuçlar ilk aşamada tutulabilir. Sayfa yenilenince korunmadığı açıkça yazılır. “Kalıcı görev geçmişi” adı ancak sunucu ve kayıt ilişkisi tamamlandığında kullanılır.

### Loglar dört ayrı bölümde

Tek bir karışık akış veya bütün ekranı dolduran ham log kutusu kullanılmaz.

| Kayıt bölümü | Ne gösterir? | Kaynak ve sınır |
| --- | --- | --- |
| Bildirimler | Ajanın kullanıcıya ilettiği haber, tarih/saat, ajan, varsa ilgili görev bağlantısı | `/notifications`; hassas mesaj kapalı başlar |
| Çalışma kayıtları | Bir görevin çağrıları: sıra, zaman, ajan, model, süre, durum; token ve maliyet açılan ayrıntıda | `/trace?task_id=...`; aynı ajanın tekrarlanan çağrıları birleştirilmez |
| Karar kayıtları | Onaylanan ve reddedilen istekler, eylem, ajan, kaynak, neden | `/approvals?status=approved` ve `rejected`; gösterilen mevcut zaman “İstek zamanı”dır |
| Sistem ve hatalar | Başarısız çağrılar, yüklenemeyen ajan klasörleri, panelin bağlantı hataları | Trace `error`, ajan listesindeki atlamalar ve o oturumdaki bağlantı hataları; bunlar ayrı alt başlıklar olur |

Sistem bölümünde sunucunun ham çalışma günlüğü varmış gibi davranılmaz. Mevcut uçlar hata yığını veya bütün zamanlayıcı olaylarını vermiyor. Sistem bildirimi ayrımında metin tahmini kullanılmaz; sunucu bir olay türü sağlamadan bu kayıtlar Bildirimler içinde kalır.

Kayıt etkileşimleri:

1. Her bölümün kendi listesi, boş durumu ve yükleme hatası vardır. Birinin hatası diğerini boşaltmaz.
2. Uygun bölümlerde tarih aralığı, ajan ve görev kimliği filtresi bulunur. Filtre sonucu yoksa “Bu filtrelere uyan kayıt yok” yazılır.
3. Bildirimler ve kararlar yeni tarihten eskiye; seçili görevin çağrıları çalışma sırasıyla gösterilir.
4. Bir göreve geçildiğinde başlıkta görev kimliği görünür. “Tüm görevler” açık bir geri dönüş kontrolüdür.
5. Aynı olay farklı görünümlerde incelenebilir, fakat yeni olay gibi çoğaltılmaz. Kayıt kimliği korunur.
6. İlk sürümde mevcut uçların döndürdüğü veri filtrelenebilir. Veri büyüdüğünde sunucu tarafında sayfalama gerekir; arayüz bütün geçmişin yüklendiğini varsaymaz.
7. Otomatik yenileme açık ayrıntıyı kapatmaz ve kullanıcının kaydırmasını değiştirmez. Yeni satırlar için “Yeni kayıtlar var” bağlantısı gösterilir.

### Kullanım ve kota dili

- “Ofis çağrıları”: Trace kaynaklı sağlayıcı çağrıları, giriş/çıkış tokenları, süre ve kayıtlı maliyet. Başarısız denemeler ayrıca görülebilir.
- “Yerel sınırlar”: Yapılandırılmış günlük/aylık çağrı limiti ve bütçe. Sunucudan okunmadan sayısal değer veya doluluk çubuğu gösterilmez.
- “CLI kayıtlarından kullanım”: Kaynak ve okuma zamanı ile sunulur. Ofis dışı oturumları içerebilir; ofis çağrılarıyla toplanmaz. Kesin dönem tüketimi izlenimi verilmez.
- “Abonelikte kalan kota”: Güvenilir veri yoksa “Bilinmiyor” yazar. Token toplamından kalan yüzde üretilmez.
- “Kayıt yok”, “Eksik veri” ve gerçek sıfır farklı durumlardır. Hata çağrısındaki sıfır token veya sıfır maliyet, kesin ücretsiz kullanım diye açıklanmaz.
- Kullanım ekranı için yeni okuma uçları gereklidir. Bu uçlar tamamlanana kadar yalnız eldeki çağrı kayıtları gösterilir; kalan alanlarda veri bağlantısının henüz bulunmadığı belirtilir.

### Hassas içerik ve işlem davranışı

Hassas metin üzerinde opak bir örtü ve “Hassas içerik: göster” düğmesi bulunur. Açılınca “Yeniden gizle” görünür. Başka göreve geçildiğinde ve yeni sonuç geldiğinde örtü kapanır. Örtülü metin liste özetlerine, arama önizlemesine veya hata bildirimine taşınmaz.

Onay ayrıntısı ve tercihler için güvenilir hassasiyet bilgisi eklenene kadar içerik ihtiyatlı biçimde örtülür. Karar düğmeleri, kullanıcı işlem ayrıntısını açıp gördükten sonra kullanılabilir. Görünür kalan başlıkta ajan ve kayıt kimliği yeterlidir.

Onay vermek ile işlemin tamamlanması ayrı durumlardır. İşlem hata döndürürse “Karar kaydedildi; işlem sonucu alınamadı” gibi gerçek durumu anlatan mesaj gösterilir. Sunucu başarılı yürütme kanıtı vermeden “Tamamlandı” yazılmaz.

## 3. Üç farklı görsel yön

Ortak sınırlar: Mor degrade, cam yüzey, dekoratif istatistik kutusu ve her yere ikon yok. Renk yalnız seçim, durum ve eylem önceliği taşır. Gövde yazısı en az 16 px; uzun yanıtlar rahat satır aralığıyla okunur. Durumların metin karşılığı vardır.

### A. Çalışma defteri

**Fikir:** Panel, geniş bir yazı masası ve kenarındaki düzenli konu dizini gibi görünür.

**Palet:** Zemin `#F5F1E8`, içerik `#FFFDF8`, ana metin `#252923`, ikincil metin `#62685E`, çizgi `#D5D7CC`, vurgu `#315B46`, uyarı `#805318`, hata `#A43832`.

**Yazı tipi:** Gövde ve kontroller `system-ui`; bölüm başlıkları Georgia; teknik kimlikler `ui-monospace`. Dışarıdan font indirilmez.

**Yerleşim:** Solda 190 px konu dizini; sağda en fazla 900 px okunabilir çalışma yüzeyi. Başlıklar, boşluk ve ince çizgiler grupları ayırır. Kart yığını yok. Aşağıdaki öğeler aynı anda bütün sayfalarda bulunmaz; seçili bölümün içeriği değişir.

```text
+----------------------------------------------------------+
| agent-office                         Yenile | Son okuma   |
+---------------+------------------------------------------+
| Calisma       | Calisma                                  |
| Onaylar (2)   | [ Gorevini yaz...                      ] |
| Ajanlar       | [Gonder]                                 |
| Kayitlar      |------------------------------------------|
| Kullanim      | Istek / gorev kimligi                    |
| Tercihler     | Birlesik yanit                           |
|               | Sorular                                  |
|               | [Ajan ciktilari] [Calisma kayitlari]      |
+---------------+------------------------------------------+
```

**Artı:** Uzun yanıt okumak rahat; teknik kayıtlar gerektiğinde açılır; sıcak ama süssüz bir kimliği vardır.

**Eksi:** Çok sayıda çağrıyı aynı anda karşılaştırmak için Kayıtlar bölümüne geçmek gerekir. Başlık serifinin gövdeyle dengesi dikkat ister.

### B. Operasyon tezgâhı

**Fikir:** Panel, kayıt seçme ve ayrıntı inceleme işini hızlandıran yoğun bir teknik çalışma tezgâhıdır.

**Palet:** Zemin `#171C20`, yüzey `#22292E`, metin `#EDF1F3`, ikincil metin `#B1BBC2`, çizgi `#465159`, vurgu `#80C7D1`, uyarı `#E6B86A`, hata `#F28E82`.

**Yazı tipi:** Gövde `system-ui`; kayıt satırları ve kimlikler `ui-monospace`. Uzun sonuçlar sabit genişlikli yazıyla gösterilmez.

**Yerleşim:** Üstte yatay gezinme, altında liste ve ayrıntı olmak üzere iki kalıcı bölme. Kayıtlar ekranında sol bölüm filtrelenebilir satırlar, sağ bölüm seçilen kaydın ayrıntısıdır. Alt şerit yalnız gerçek işlem durumunu gösterir.

```text
+----------------------------------------------------------+
| agent-office  Calisma Onaylar Ajanlar Kayitlar Kullanim ...|
+--------------------------+-------------------------------+
| Bildirim / Cagri / Karar / Sistem                         |
| Tarih [     ] Ajan [   ]  Gorev [          ]              |
+--------------------------+-------------------------------+
| 21:42  gorev 12  basarili | Gorev 12 / secili cagri        |
| 21:41  gorev 11  hata     | Ajan, model, sure              |
| 21:39  gorev 10  basarili | Token ve maliyet               |
| ...                      | Ilgili goreve git              |
+--------------------------+-------------------------------+
| Son okuma: 21:43                            [Yenile]     |
+----------------------------------------------------------+
```

**Artı:** Yoğun kayıt inceleme ve hata takibi hızlıdır; liste ile ayrıntı arasında bağ kaybolmaz.

**Eksi:** Günlük görev yazma deneyimi teknik hissedebilir. Dar ekranda iki bölme sırayla gösterilmelidir; yoğunluk dikkatli sınırlandırılmalıdır.

### C. Ofis bülteni

**Fikir:** Panel, yapılacak kararları ve son haberleri öne alan sade bir günlük bülten gibi çalışır.

**Palet:** Zemin `#FFFFFF`, yardımcı yüzey `#F2F4F6`, metin `#172A3A`, ikincil metin `#536575`, çizgi `#CBD4DB`, vurgu `#2457A6`, uyarı `#865400`, hata `#AF392D`.

**Yazı tipi:** Gövde `system-ui`; büyük sayfa başlığı ve sonuç başlıkları Georgia; sayılarda hizalı rakamlar. Teknik alanlarda `ui-monospace`.

**Yerleşim:** Tam genişlikte başlık ve altındaki metin menüsü. Ana sayfada büyük görev girişi; altında geniş sonuç sütunu ile dar karar/bildirim sütunu. Ayrım kutularla değil dikey çizgi ve bölüm başlıklarıyla yapılır. Kayıtlar ayrı tam genişlikli sayfadır.

```text
+----------------------------------------------------------+
|                      agent-office                        |
| Calisma  Onaylar  Ajanlar  Kayitlar  Kullanim  Tercihler   |
+----------------------------------------------------------+
| Bugun neyi halledelim?                                    |
| [ Gorevini yaz...                             ] [Gonder]  |
+------------------------------------+---------------------+
| Secili gorev                       | Karar bekleyenler   |
| Istek ve yanit                     | Eylem / ajan        |
|                                    | [Onaylari ac]       |
| Ajan ciktilari                     |---------------------|
| [Kayitlari incele]                 | Son bildirimler     |
+------------------------------------+---------------------+
```

**Artı:** Karar bekleyen işler ve haberler hızlı fark edilir; gündelik kullanımda ferah ve tanıdıktır.

**Eksi:** Bildirim sütunu uzun yanıt okurken dikkat bölebilir. Çok sayıda onay olduğunda ana sayfada yalnız kısa liste tutulmalıdır; esas işlem Onaylar sayfasına taşınır.

Bu yönler yalnız renk değişimi değildir: A konu dizini ve tek okuma yüzeyi, B liste/ayrıntı tezgâhı, C bülten ve yan sütun düzenidir.

## 4. Önerilen yön

**A: Çalışma defteri.** Panelin temel işi istek yazmak, yanıt okumak ve gerektiğinde karar vermek. Tek odaklı okuma alanı bu akışa uyuyor. Kayıtların ayrı bölümlere taşınması da kullanıcının istediği ayrımı doğrudan sağlıyor.

Krem zemin, koyu yeşil vurgu, düz yüzeyler ve ölçülü tipografi hazır yapay zekâ panosu hissinden uzak bir kimlik kurar. Ajanlar avatar veya dekoratif kartlarla değil, rolü ve çalışma düzeni anlaşılır satırlarla sunulur. Kayıtlar sayfası daha yoğun olabilir; bu yoğunluk çalışma sayfasına taşınmaz.

Bu seçim bir tasarım önerisidir. Daha hızlı kullanım sağladığı henüz ölçülmedi. Uygulama sonrasında aynı görevlerle yanıtı bulma, ilgili çağrıyı açma ve onay ayrıntısını bulma süreleri karşılaştırılmalıdır.

### Önerilen yönün somut kuralları

- Masaüstünde en fazla 1280 px toplam alan, 190 px gezinme, en az 24 px sütun aralığı; yanıt metninde yaklaşık 65 ila 80 karakter satır uzunluğu.
- 960 px altında gezinme üstte çok satırlı metin menüsüne dönüşür. 600 px altında onay ve ajan satırları etiketli dikey bilgi grupları olur.
- Gövde 16 px ve 1,6 satır aralığı; sayfa başlığı 28 px; ikincil bilgiler en az 14 px. Sayılar sağa hizalanır.
- Köşe yuvarlama en fazla 4 px; dekoratif gölge yok. Eylem düğmeleri ve seçili bölüm dışında geniş renk dolgusu kullanılmaz.
- İlerleme yüzdesi uydurulmaz. İstek sürerken küçük hareketli gösterge ve “Yanıt bekleniyor” yazısı yeterlidir. Genel animasyonlar kısa geçişlerle sınırlı; işletim sisteminin hareket azaltma tercihi gözetilir.
- Tarih ve saat açık gösterilir. Sunucudaki zaman alanları saat dilimi taşımadığından veri sözleşmesi netleşmeden UTC dönüşümü yapılmaz.
- İşlem düğmesi beklerken tekrar gönderim engellenir. Boş görev gönderilmez; örnek metin sessizce gerçek isteğe dönüşmez.

## 5. Uygulama adımları ve kabul ölçütleri

Bu bölüm sonraki uygulama içindir. Bu çalışma kapsamında yalnız plan dosyası oluşturulur.

| Sıra | Küçük uygulama parçası | Kabul ölçütü |
| --- | --- | --- |
| 1 | Mevcut bilgileri yeni altı bölüme eşleştir; veri alanlarını ve eksikleri listele | Envanterdeki her bilgi bir bölüme atanmış; eksik uçlar ayrıca işaretli; kalıcı geçmiş, canlı ilerleme veya abonelik kotası mevcut özellik diye sunulmuyor |
| 2 | Çalışma defteri görünümünün sayfa iskeleti, yazı ve renk kurallarını uygula | 1440, 960 ve 390 px genişliklerde gezinme ve ana işlemler erişilebilir; sayfa genelinde yatay taşma yok; normal metin kontrastı en az 4,5:1 |
| 3 | Görev girişi ve sonuç alanını ayır | Boş metin gönderilmiyor; işlem sırasında ikinci gönderim engelli; istek, görev kimliği ve yanıt birlikte kalıyor; onay sonucu görev yanıtını silmiyor |
| 4 | Hassas içerik örtüsünü ortak davranış haline getir | Hassas yanıt, bildirim, onay ayrıntısı ve tercih kapalı başlıyor; göster/gizle çalışıyor; başka kayda geçişte tekrar kapanıyor; liste ve önizlemede hassas metin görünmüyor |
| 5 | Onaylar sayfasını ve satır ayrıntısını oluştur | Ne yapılacağı ve hedef açıkça okunabiliyor; onay ve ret ayrı; işlem sırasında düğmeler kilitli; 409 yanıtında kayıt yenileniyor; onay kararı yürütme başarısı diye gösterilmiyor |
| 6 | Ajanlar ve Tercihler bölümlerini taşı | Ajan rolü, model, tüm tetikleyiciler ve kapalı nedenleri görünür; atlanan klasörler ayrı; elle çalıştırma sonucu ilgili göreve bağlı; tercih silme hatası aynı satırda anlaşılır |
| 7 | Kayıtlar içinde Bildirimler ve Çalışma kayıtlarını ayır | Bildirim ile çağrı ayrı listede; görevden açılan kayıtlar doğru görev kimliğiyle filtreli; tüm kayıtlara dönüş görünür; aynı ajanın iki çağrısı iki ayrı satır olarak korunuyor |
| 8 | Karar kayıtları ve Sistem ve hatalar bölümlerini ekle | Onaylanan/reddedilen durumlar ayrı seçilebilir; eski kararın zamanı yanlış adlandırılmıyor; hata çağrısı, atlanan ajan ve oturumluk bağlantı hatası birbirinden ayırt ediliyor; ham sunucu logu varmış izlenimi yok |
| 9 | Bölüm bazlı filtre, yenileme ve boş/hata durumlarını tamamla | Ajan, tarih ve görev filtreleri uygun listelerde çalışıyor; filtrelenmiş boş liste ile veri hatası farklı; yenileme seçili kaydı ve kaydırmayı koruyor; eski verinin son başarılı okuma zamanı görünür |
| 10 | Kullanım için salt okuma veri sözleşmesini ve sunucu uçlarını ekle | Ofis çağrıları, yerel limitler ve CLI kapsamı ayrı alanlar; kaynak ve ölçüm zamanı var; eksik alan sıfır yapılmıyor; gerçek abonelik kalan kotası yoksa Bilinmiyor |
| 11 | Kullanım tablosunu bağla | Ekrandaki toplam seçili veri kümesiyle karşılaştırıldığında aynı; ofis ve CLI sayıları birbirine eklenmiyor; kaynak kapsamı görünür; yerel limit bilinmeden yüzde çizilmiyor |
| 12 | Kalıcı görev geçmişini ayrı bir sunucu parçası olarak ekle | İstek, yanıt ve çağrılar görev kimliğiyle ilişkilendiriliyor; eski eşleşmeyen kayıtlar tahminle bağlanmıyor; yenilemeden sonra doğru görev yeniden açılıyor; hassasiyet bilgisi geçmişte korunuyor |
| 13 | Artan kayıt hacmi için sayfalama ve hata ayrıntısını tamamla | Sunucu tarafındaki filtre ve sayfalama birlikte çalışıyor; aynı kimlik iki sayfada yinelenmiyor; toplam bilinmiyorsa sayı uydurulmuyor; hassas içerik hata ayrıntısına sızmıyor |
| 14 | Gerçek panelde uçtan uca kullanım kontrolü yap | Görev yazma, hata alma, hassas içeriği gizleme, ajan çalıştırma, onay/ret, tercih silme ve kayıt filtreleme gerçek çalıştırmayla denenmiş; sonuçlar geçti/kaldı olarak kaydedilmiş; yapılmayan denemeler doğrulanmadı diye belirtilmiş |

### Son kabul senaryoları

1. Bir görevden sonra yalnız o görevin çağrılarını iki seçimden fazla yapmadan açabilmek.
2. Yeni bir onay kararından sonra önceki görev yanıtına yeniden erişebilmek.
3. Hata veren çağrıyı bulurken sıradan bildirimleri taramak zorunda kalmamak.
4. Hassas içeriği açıp yeniden gizlemek; görev değiştirince açık bırakmamak.
5. Kullanım ekranından ölçülen tüketim, yerel sınır ve bilinmeyen abonelik kotasını birbirine karıştırmadan okuyabilmek.
6. Dar ekranda eylemin hedefini ve Onayla/Reddet düğmelerini aynı ayrıntı akışı içinde görebilmek.

Öncesi ve sonrası süreleri ancak uygulama sonrasında ölçülür. Karşılaştırma tablosunda senaryo, eski süre, yeni süre ve hata sayısı bulunur; yavaşlayan veya başarısız olan akışlar da aynen raporlanır.
