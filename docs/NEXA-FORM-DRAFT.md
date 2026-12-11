# NEXA Hafta 6 · form taslağı

Bu taslağı gönderimden önce kendi gözlemlerine göre kontrol et. Doğrulanmamış
ölçümleri, insan değerlendirmesini ve teslimi tamamlandı diye işaretleme.

[Asıl Hafta 6 teslim formu](https://forms.gle/UCVg5MwHcVcDzxBZA). Alttaki
metinler gönderilmedi.

## Formdaki alanlara hangi link girilir?

| Form alanı | Uygun kanıt |
| --- | --- |
| Task 1 · Repo Linki | [İnceleme dalındaki repo](https://github.com/Biontra/agent-office/tree/fix/agent-office-chat-acceptance) |
| Task 1 · Ajanların karşılaştırma dokümanı | [Ajan karşılaştırması](AGENTS_COMPARISON.md) |
| Task 2 · Ajanlar ne yapıyor / farkı ne? | [Ajan kartları](agents/) |
| Task 4 · Model benchmark dokümanı | [Model rehberi](MODEL_GUIDE.md). Eski pilot sonuç; üç model kıyası tamamlandı diye yazma. |
| Task 5 · Promptlar ve sonuçlar | [Test klasörü](../tests/). Promptlar mevcut; istenen tam sonuç CSV’si yok. |
| Task 6 · Tek seçim | **Readme ingilizce** en net doğrulanan seçenek. Akran kurulumunu veya üç dakikalık demoyu tamamlandı diye seçme. |

Ad soyadı, çalışma saatlerini ve kişisel değerlendirmeyi kendin doğrula.
Task 8 için saat kaydı yoksa tahmin uydurma.

## 1 · Mimari

Agent Office yerelde çalışan bir sohbet ekranıyla başlıyor. Sekreter gelen
isteği doğrudan yanıtlayabiliyor, eksik bir bilgi varsa sorabiliyor veya
uzmanlardan bir iş akışı kurabiliyor. Repoda görev alanları ayrı 12 uzman
tanımlı. YAML üzerinden model ve yedek zincir değiştirilebiliyor; model
kimliklerinin tanımlı olması gerçek bağlantı kanıtı değil. Yerel açılış için
GitHub’daki kurulum komutlarını, model farkı için ayrı ölçüm sonuçlarını
göstereceğim.

## 2 · Uzmanlar

Ajan kartlarında rol, araç ve izinler ayrı ayrı anlatılıyor. Takvim, ders notu,
repo, video, abonelik, fizik ve 3B gibi farklı işler tek sohbetten istenebiliyor.
Örneğin video seçilmiş aralığı onaydan sonra kesip yeni MP4 üretiyor. Fizik
partneri bir iddiayı doğrudan çözmek yerine soruyla sınamaya yardım ediyor.
Proaktif tetikler yapılandırılmış durumda; bu, hepsinin gerçek veri üzerinde
başarıyla çalıştığını göstermiyor.

## 3 · MCP, hafıza, onay

Ofis stdio üzerinden dış MCP istemcilerine sekretere görev gönderme aracı
sunuyor. Mac testinde dosya sistemi ve salt okunur takvim aracı yanıt verdi;
web fetch paketi o ortamda kurulu olmadığı için üçüncü bağlantıyı tamamlandı
saymadım. Üç ayrı beceri dosyası var: haftalık rapor, mail üslubu ve Sokratik
sorgu. Tercihler, model izi ve bekleyen onaylar SQLite’ta tutuluyor. Dış
içerikteki talimatlar kullanıcı komutu sayılmıyor; gerçek işlem onay ekranından
ayrı geçiyor.

## 4 · Model rehberi

Rehberde eski uzman denemelerini ve bilinen sınırlarını ayrı gösteriyorum.
Aynı görevleri çözmeyen uzmanların puanlarından bağımsız bir model sıralaması
çıkarmak doğru olmaz. Yerel Mac’te çalışan Gemini ayarı, çok sağlayıcılı
ödev ölçümünün yerine geçmiyor. İş türü başına üç modelin aynı koşullarda
çalışması ile gecikme, maliyet ve Türkçe kalitesi eksik ölçümlerdir. Hafta 5
fine-tune modelinin eş koşullarda kıyasını tamamlanmış göstermiyorum.

## 5 · Test ve görev seti

Ana JSONL dosyasında 300 sentetik görev ve ayrıca 31 yedek var. Yapı ve
uygulama testlerini ilgili yayın dalından çalıştırmak mümkün. Bunlar 40 insan
sorusunun ya da elle incelenmiş sentetik örneklerin yerine geçmez. Mevcut
etiketlerde insan yazarlı ve elle incelenmiş satır görünmüyor. Aynı görevlerle
ücretsiz, ucuz ve yerel sekreterin ölçüldüğü tam koşu doğrulanmadığı için
nihai başarı oranı vermiyorum.

## 6 · GitHub ve demo

İngilizce README’de mimari, yerel kurulum ve 43,7 saniyelik kısa GIF var. GIF
sahte model yanıtlarıyla kaydedilmiş; onay ve akış davranışını gösteriyor,
model performansını göstermiyor. Gerçek kişisel hesaplar ve anahtarlar demo
kaydı veya repoya girmemeli. CI için çevrimdışı test ve sır tarama adımları
eklendi. Ayrı bilgisayarda akran kurulumu ve tek işin üç veya dört uzmandan
geçtiği üç dakikalık kayıt ayrıca doğrulanmalı.

## 7 · Okumalar

**Ana makale:** [Building effective agents](https://www.anthropic.com/research/building-effective-agents)

Makale, belli adımların kodla tanımlandığı iş akışlarıyla kararları dinamik
veren ajanları ayırıyor. Basit bir süreç yeterliyse öngörülebilirliği nedeniyle
önce onu tercih etmek gerektiğini savunuyor. Agent Office’te birinci eşleşme
**routing**: sekreter, ders notu aramasını kütüphaneciye, video isteğini video
ajanına ayırıyor. İkincisi **orchestrator–workers**: sekreter karmaşık işi
sıralı alt görevlere bölüyor ve uzman sonuçlarını birleştiriyor. Üçüncüsü
**evaluator**: kalite ajanı sonucu kaynakla kıyaslıyor; bunu her görevde
çalışan sınırsız bir düzeltme döngüsü olarak tanımlamıyorum.

**Ek 1:** [How we built our multi-agent research system](https://www.anthropic.com/research/multi-agent-research-system)

Makale, iş veren liderin bir alt ajana yalnızca konu adı söylemesinin yeterli
olmadığını anlatıyor. Birinci kural, tek ve açık hedef ile beklenen çıktıyı
belirtmek; örneğin kaynak sayfası isteyip genel konu özeti istememek. İkinci
kural, kullanabileceği kaynakları ve işlem sınırlarını belirtmek; örneğin
sadece oku, takvime yazma. Bu iki kural belirsiz görevleri ve gereksiz iş
tekrarını azaltıyor. [Sekreter prompt’unda](../secretary/prompt.md) bunun ilk
izini şu satırda görmek mümkün: “Her adım için uzmanın adını ve ona gidecek
kısa alt görevi yaz.”

**Ek 2:** [Equipping agents for the real world with Agent Skills](https://www.anthropic.com/research/equipping-agents-for-the-real-world-with-agent-skills)

Makaledeki fikir, beceri başlığını ve kısa açıklamasını gösterip ayrıntıları
ihtiyaç olduğunda yüklemek. Bu sayede her isteğe her prosedürü eklemek
gerekmiyor. Agent Office’te örnek dosya
[skills/sokratik-sorgu/SKILL.md](../skills/sokratik-sorgu/SKILL.md). Bunu ayrı
yazmanın nedeni, karşı-soru sorma yönteminin fizik partneri için yararlı ama
takvim, dosya arama veya video işinde gereksiz olması. Beceri çalışma biçimini
öğretiyor; bir dosyaya erişim veya dış işlem izni vermiyor.

## 8 · Commit ve teslim

Repoda ilk commit 6 Aralık’ta ve altıdan fazla commit üçten fazla güne
yayılıyor. Bazı çalışmalar gece saatlerine de sarktı; zaman kuralına tam
uyulduğunu iddia etmiyorum. Forma bu sayfadaki doğrulanmış kanıtların repo
bağlantılarını koymak gerekir. Eksik benchmark ve akran kurulumunu
tamamlanmış iş gibi yazmayacağım. Form gönderilmeden veya alındı teyidi
görülmeden teslimi tamamlandı saymıyorum.
