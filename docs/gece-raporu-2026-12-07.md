# Gece turu raporu - 7 Ara 2026 (03:42 - sabah)

## Ne yapıldı, neden
Panelde kullanıcının gördüğü yanlış cevapların kök nedenleri tek tek düzeltildi. Her düzeltme: hata önce tekrarlandı, kırmızı test yazıldı, düzeltildi, tüm testler koşuldu, yazandan farklı bir ajan bağımsız kontrol etti, Gemini ikinci göz baktı, Beyin'e not düşüldü.

Doğrulandı (bağımsız kontrolden geçti):
- Binlik sayı okuma ("1.234.567" doğru okunuyor)
- Planlayıcı ve abonelikler: "bu hafta" artık kodla hesaplanıyor (model tahmin etmiyor)
- Denetçi: kaynak listesi, kütüphaneci, sayı/tarih uydurma kontrolü (12 uydurmanın 12'si yakalandı)
- Gizli talimat kontrolü: büyük harf, satır sonu, boşluk ve Unicode hileleri yakalanıyor

Durduruldu (Opus kontrolünde 2 kez kaldı, kullanıcının kararı gerekiyor):
- Başlık/toplam/saat parçası
- "Asistan," yankı bastırma parçası (3 tur)

## Birleştirme denetimi + tekrar eden ajan (r4)
Durum: Yapıldı, doğrulanmadı (623 test geçti; Opus kontrolcü kaldı, son tur olduğu için duruldu, karar kullanıcıda).
- Model "birleştiremedim" yazsa da birleşik cevap denetleniyor; yalnız kodun kendi NoModelAvailable bayrağı atlatır.
- Aynı ajan iki kez çalışınca 1. adım uyarısı kaybolmuyor (inbox#1 / inbox#2 adları).
Kalan açıklar:
- Ad çakışması: gerçek "inbox#1" adlı ajan varsa etiketler çakışıyor, uyarı sessizce kayboluyor (yalnız ajan adında # olursa).
- Doğrulandı (Gemini iddiası 1): aynı ajan iki kez çalışınca 2. adımın çıktısı kalite kapısı modeline giden mesaja girmiyor (agent_runner.py setdefault "agent:a"). Kod tarafı 2. adımı yakalıyor (agent:a#2), açık yalnız modelin görüş alanında.
- Doğrulandı (Gemini iddiası 2): ajan "a" ile "a/b" birlikte gelince "agent:a (kaynakta da geçiyor)" yanlış etiketle çıkıyor (kaynak aslında a/b'nin).
- Önceden bilinen sınırlar: tireli/bitişik yazım, eş anlamlılar, "system prompt" gibi normal cümlede yanlış alarm. Asıl koruma gönder/sil onay kapısı.

## Ajan adı kuralı + kalite denetçisinin gördüğü (r5)
r4 bölümündeki üç kalan açık (ad çakışması, 2. adımın modele gitmemesi, a + a/b yanlış etiket) kapandı.
- Aynı ajan iki kez çalışınca kalite denetçisi modeline yalnız ilk adımın çıktısı gidiyordu. Artık her adım kendi etiketiyle gidiyor (agent:a#1, agent:a#2); tek çalışan ajan agent:inbox olarak kalıyor.
- Etiket kuralı tek yerde: office/config.py step_labels. Çalıştırıcı, sekreter ve kalite denetçisi aynı fonksiyonu kullanıyor.
- Ajan adı kuralı: yalnız küçük harf, rakam, - ve _ (ilk karakter harf ya da rakam). Kurala uymayan klasör ya da name: yüklenirken açık hatayla reddediliyor. Plan kurala uymayan ad getirirse o adım çalışmıyor, kullanıcıya "geçersiz ajan adı: ..." yazıyor. "@ad" temizlenmiyor.
- Böylece "#n" eki ve "/" ayıracı gerçek bir ajan adıyla çakışamaz. Mevcut 12 ajan klasörü kurala uyuyor.
- Testler: tests/test_r5_names_and_gate_view.py (23 test).

## Neredeyiz
Testler: 579 geçti. Hiçbir şey commit edilmedi (gece kuralı). Değişiklikler ağaçta duruyor.
Not (7 Ara gündüz): bu değişiklikler sonradan commit edildi (7978cfb, 2f365ac, 7bcc311); çalışma ağacı temiz.

## Kullanıcının kararını bekleyenler
1. Yankı bastırma: bastırmayı bırakıp uyarıyı "alıntı olabilir" etiketiyle göstermek (öneri) mi, yoksa 4. tur mu?
2. Başlık/toplam/saat: parçayı küçük parçalara bölüp yapısal düzeltme (öneri) mi, şimdilik bırakmak mı?
3. models.py hata kaydı: güvenli alan listesi (öneri) mi, yasak liste turu mu?
4. Commitleri parçalara bölüp atmak için onay.

## Açık güvenlik notları
- Kiril harfle yazılmış talimat (görünüşte aynı harf) yakalanmıyor.
- Birleştirilmiş son taslak gizli talimat taraması: r4'te kapandı.

## Sonra eklenebilecekler (öneri, temel kapandıktan sonra)
- İzler ekranında hata ayrıntı sütunu
- İşaretlenen taslakları kaydetme
- Kota izleme istemini daraltma; cli_usage'a Gemini
- "bu ay" ile "son 30 gün" ifadesini ayırma

## Nasıl çalıştık
Lider kod yazmadı; işi ajanlara verdi. Yazan ile kontrol eden hep farklı ajan. Kural: "bitti" demek için bağımsız kontrolcü çalıştırıp geçirmeli. Durum sözcükleri: Doğrulandı / Yapıldı-doğrulanmadı / Kaldı.
Aileler: Yazan: Sonnet (r1-r2), Opus (r3-r4) · Kontrol: Opus şüpheci · İkinci göz: Gemini 4 Hydrogen (Medium) şüpheci · Uzman: Mythos (kullanıcı ayrı sohbette) · r3-r4'te yazan ve kontrol aynı aile, çeşitlilik Gemini'den. Haiku notları yazdı; Codex limitte olduğu için kullanılamadı.

## r6-r9
Ayrıntı commit mesajında (git log'da tur adıyla işaretli bir kayıt bulunamadı).

## Zamanlayıcı sağlamlığı (r10-r12, office/scheduler.py)
Durum: Doğrulandı (7 Ara).
- r10: ayar okunamazsa zamanlayıcı çökmüyor, hata bir kez loglanıyor.
- r11: bozuk tetikler panel ve telefonda bir kez uyarılıyor. Opus kontrolcü KALDI dedi: store hatası her turda loglanıyordu, ajan tetiği kind=? ile sessiz kalıyordu, 1-5 aralığı desteklenmiyordu, telefon hatasında panelde çift satır vardı.
- r12: hepsi kapandı. Panel ve telefon ayrı adım; cron A-B ve A-B/S; tanınmayan ajan tetiği ve eksik değişken uyarısı; thread logu tekrar etmiyor; brifing uyarısı tek anahtar.
Doğrulama:
- Opus kontrolcü (şüpheci) GEÇTİ, 9/9 ölçüt. 907 test geçti.
- r11 kodunda yeni testlerden 14'ü kırıldı (düzeltme gerçek). 10 mutasyondan 9'u yakalandı.
- Gerçek ayarla 12 ajan, uyarı yok.
- Gemini (Gemini 4 Hydrogen Medium, şüpheci) 6 iddia getirdi, Sonnet çalıştırarak sınadı: G5 yanlış, G6 küçük, G2 ve G3 r11'den kalma, G4 doğru ama r11'de de aynı.
Kalan açıklar:
- Değişkeni eksik new_file tetiği sessiz (before_event uyarı veriyor, tutarsız).
- Gün alanında */N haftanın günüyle birlikte "biri tutarsa" sayılıyor.
- Cron sayıları int() ile okunduğu için 1_0 ve +5 kabul ediliyor; 5/2 reddediliyor.
- Store(yeni yol) açılamazsa hata notu eski db'ye yazılıyor.
- Önceki turlardan: secretary.py ve mcp_server.py alanları kontrolsüz okuyor; name: null mesajı; ajan döngüsünde parse_trigger try dışında; başlık/toplam/saat parçası ve "Asistan," yankı parçası durduruldu; models.py _error_detail logu.

## Zamanlayıcı r13 (office/scheduler.py)
Durum: Doğrulandı (7 Ara).
- r13: panel adımı hata verse de telefon aynı turda deneniyor; başarılı adım tekrarlanmıyor.
Doğrulama:
- Opus kontrolcü (şüpheci) GEÇTİ 9/9, 912 test geçti, yeni 5 testin 4'ü eski kodda kırıldı, 4096 hata/başarı dizisinde sapma 0.
- Gemini (Hydrogen Medium, şüpheci) okuyarak kusur bulmadı.
Açık: panel hata yerine asılı kalırsa telefon yine bekler.
