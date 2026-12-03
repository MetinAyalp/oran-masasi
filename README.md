# Oran Masası — Futbol Oran Analizi ve Tahmin

Dünyadaki futbol liglerinin oranlarını çeker, ligleri ayrı ayrı listeler ve her maç için olasılık, değer ve tahmin hesaplar. Uygulama kendi bilgisayarınızda çalışır ve tarayıcıda açılır.

## Kurulum (Mac)

1. Zip'i açın ve **Oran Masası Başlat** dosyasına çift tıklayın.
2. İlk seferde Mac, dosyanın "internetten indirildiği" uyarısını verebilir. Bu durumda dosyaya **sağ tıklayıp Aç**'ı seçin, çıkan pencerede yine **Aç**'a basın. Bunu yalnızca bir kez yaparsınız.
3. Python 3 kurulu değilse uygulama sizi python.org'daki indirme sayfasına götürür. Python'u kurup dosyaya tekrar çift tıklayın.
4. İlk açılışta gerekli paketler kurulur (1-2 dakika), ardından Chrome'da **http://localhost:8000** açılır.

Uygulama, açılan Terminal penceresinde çalışır. Kapatmak için o pencereyi kapatın.

**Güncellemeler kendiliğinden gelir:** Başlatıcı her çift tıklamada GitHub'daki (MetinAyalp/oran-masasi) en son sürümü kontrol eder ve varsa indirir. API anahtarlarınız (`.env`), tahmin kayıtlarınız (`data/`) ve önbellek bu sırada silinmez. Uygulama açıkken gelen bir güncellemeyi almak için Terminal penceresini kapatıp başlatıcıya tekrar çift tıklayın.

**iddaa oranları:** Maç ayrıntısındaki ve kupondaki "iddaa oranı" kutusuna iddaa'daki oranı yazarsanız değer ve beklenen getiri o orana göre hesaplanır. Üstteki "Oran kaynağı" menüsünden iddaa'yı seçerseniz yabancı sitelerin oranları değer hesabına hiç girmez.

API anahtarı girmeden de çalışır; o durumda **demo verisi** gösterilir (gerçek oran değildir).

## Veri modu (sağ üst)

- **Demo:** Örnek veri. Hiç kredi harcamaz.
- **Kayıtlı:** Daha önce çekilmiş gerçek veri. Hiç kredi harcamaz; test için bunu kullanın. Verisi olmayan bir lig açtığınızda "Bir kez canlı çek" düğmesi çıkar (yaklaşık 2 kredi), sonra o lig kayıtlı veriden açılır. Başlamış maçlar gizlenir; sonuç güncelleme yapılmaz.
- **Canlı:** Servisten güncel veri. Önbellek süresi dolunca kredi harcar.

## API anahtarları (ücretsiz)

| Servis | Ne için | Nereden | Ücretsiz kota |
|---|---|---|---|
| The Odds API | Bahis sitelerinin oranları | the-odds-api.com | Ayda 500 kredi |
| API-Football | Puan durumu, gol ortalamaları, form | dashboard.api-football.com | Günde 100 istek |

Anahtarları uygulamadaki **Ayarlar** penceresine girin. Anahtarlar bu klasördeki `.env` dosyasına kaydedilir. İsterseniz `.env.example` dosyasını `.env` adıyla kopyalayıp elle de doldurabilirsiniz.

**Kalan istek hakkı:** Sağ üstteki göstergede The Odds API'nin aylık ve API-Football'un günlük kalan hakkı görünür (yeşil: bol, sarı: yarının altında, kırmızı: %20'nin altında). Üstüne tıklayınca yenilenir; bu kontrol istek harcamaz.

**Kota kullanımı:** Bir ligin oranlarını çekmek, seçili bölge başına 2 kredi harcar (maç sonucu ve alt/üst). Lig listesi ücretsizdir. Oranlar varsayılan olarak 30 dakika, puan durumu 12 saat önbellekte tutulur. Aynı ligi bu süre içinde tekrar açmak kota harcamaz. "Yenile" düğmesi önbelleği atlar ve kota harcar.

## Nasıl tahmin yapıyor?

1. **Orandan olasılık:** Her bahis sitesinin oranlarından kâr payı **Shin yöntemiyle** ayıklanır (siteler kâr payını en çok sürpriz seçeneklere yüklediği için bu yöntem orantılı yöntemden daha doğrudur). Sitelerin ortalaması "piyasa olasılığı" olur; Pinnacle 4 kat, Betfair/Matchbook/Smarkets 2 kat ağır sayılır. Her seçim için en yüksek oran ve o oranı veren site gösterilir.
   - **Bu sezonun sonuçları (ESPN):** Ücretsiz API-Football planı güncel sezonu vermediği için son bir yılın maç sonuçları ESPN'in herkese açık skor verisinden alınır (anahtar gerekmez, kredi harcamaz, `cache/espn/` altında saklanır). Puan durumu, form ve **Dixon-Coles** gol modeli bu sonuçlarla canlı maçlarda da çalışır. ESPN'e ulaşılamazsa eski yönteme dönülür.
   - **Lig ayarlarını otomatik öğren (Kriterler):** Her lig için son bir yılın sonuçlarıyla ileriye dönük test yapılır; eski maçların ağırlığı, form ve puan durumu etkisi o ligde en iyi sonucu veren değerlere ayarlanır (`data/lig_ayarlari.json`).
   - **Yalnızca emin olunanlar (Günün tahminleri):** Yalnızca istatistik modeli olan maçlar seçilir; güvenli ve orta seviyede model ile piyasanın aynı seçimi ayrı ayrı yeterince olası bulması gerekir.
2. **İstatistik modeli (Poisson):** Takımların ev ve deplasman gol ortalamaları lig ortalamasıyla karşılaştırılır, hücum ve savunma gücü bulunur. Bu güçlerden iki takımın gol beklentisi ve her skorun olasılığı hesaplanır. Maç sonucu, alt/üst, karşılıklı gol ve çifte şans olasılıkları bu skor tablosundan çıkar. Az maç oynamış takımlar lig ortalamasına doğru çekilir.
3. **Birleşik olasılık:** Üst taraftaki "Piyasa ağırlığı" kaydırıcısıyla iki kaynağın payını siz belirlersiniz (varsayılan %60 piyasa, %40 model).
4. **Değer:** En iyi oran × birleşik olasılık − 1. Pozitifse oran, hesaplanan olasılığa göre yüksek demektir. ¼ Kelly sütunu kasanın yüzde kaçının yatırılabileceğine dair temkinli bir öneridir.

İstatistik servisine eşlenmemiş liglerde (listede "oran" etiketi) ya da API-Football anahtarı yoksa, model oranlarla en iyi örtüşen gol beklentisini bulur. Böylece karşılıklı gol ve skor olasılıkları yine hesaplanır.

## Sekmeler

- **Geçmiş testi:** Modeli geçmiş sezonlarda dener. Her maç yalnızca o güne kadar oynanmış maçlar bilinerek tahmin edilir, sonra gerçek sonuçla karşılaştırılır. Stratejilerin isabeti, kâr/zararı ve ROI'si, olasılıkların doğruluğu (kalibrasyon) ve en iyi piyasa payı gösterilir. Veri football-data.co.uk'tan ücretsiz indirilir; API kredisi harcamaz.

- **Hesaplama kriterleri:** Tahminde hangi verilerin kullanılacağını seçersiniz: piyasa (bahis oranları) ve payı, sezon gol ortalamaları, puan durumu, form ve sakatlıklar. Her birinin etkisini %0–200 arasında ayarlayabilirsiniz. Sakatlık dışındakiler ek API isteği harcamaz; sakatlık varsayılan olarak kapalıdır.

- **Günün tahminleri:** Yüklü liglerdeki yakın maçlardan üç seviyede seçim: güvenli (oran 1.20–1.65, olasılık en az %68), orta risk (1.65–2.40) ve yüksek oran (2.40–7.00, pozitif değer şartıyla). Her maçtan en fazla bir seçim alınır. Seçimler başarı takibine otomatik kaydedilir. Bu bölümde otomatik yenileme ve Mac bildirimi de açılabilir.
- **Başarı:** Kaydedilen her tahminin sonucu maç bitince otomatik işlenir. İsabet oranı modelin beklediği oranla karşılaştırılır. Kâr, ROI ve kâr eğrisi seviyeye ve pazara göre ayrı ayrı gösterilir. Kayıtlar `data/oran.db` dosyasında tutulur.

- **Maçlar:** Yüklenen her lig ayrı bölümde. Satıra tıklayınca şunlar açılır: site site oranlar, olasılık karşılaştırması, skor ısı haritası, İY/MS tablosu ve ilk yarı gol olasılıkları. "Bilgileri getir" düğmesi sakatlıkları, API-Football'un kendi tahminini ve maça 2 saatten az kaldıysa ilk 11'leri gösterir.
- **Değerli oranlar:** Yüklü liglerde değeri pozitif tüm seçimler, en yüksek değerden başlayarak.
- **Tahmin oluştur:** Kendi kriterleriniz: pazarlar (İY/MS ve kesin skor dahil), oran aralığı, en düşük olasılık ve değer, zaman aralığı, ev sahibi formu, sıra farkı, gol beklentisi. Kriterleri adlandırıp kaydedebilirsiniz.
- **Puan durumu:** Seçili ligin tablosu ve son beş maç formu.
- **Kuponlar:** İstediğiniz kadar taslak kupon açabilirsiniz ("+ Yeni kupon"). Her seçime iddaa oranını, iddaa bültenindeki maç kodunu ve MBS'yi yazabilirsiniz. MBS kuralına uymayan kupon için uyarı çıkar. Kuponu iddaa'da oynadıktan sonra tutarı yazıp "Oynadım olarak kaydet"e basın; maçlar bitince "Sonuçları kontrol et" ile kupon kendiliğinden kazandı/kaybetti olur ve toplam yatırılan, dönen ve kâr gösterilir. "Kopyala" kuponu maç kodlarıyla birlikte panoya kopyalar.

Lig adının yanındaki yıldız ligi favorilere ekler; favoriler her açılışta otomatik yüklenir.

## Yeni lig eşlemek

`app/leagues.py` dosyasındaki `LEAGUES` sözlüğüne The Odds API lig anahtarını ve API-Football lig numarasını ekleyin.

## Testler

```
pip install pytest
python -m pytest tests
```

## Uyarı

Tahminler olasılık hesabıdır ve kazanç garantisi vermez. Bahis risk içerir; yalnızca kaybetmeyi göze alabileceğiniz tutarla oynayın. Bulunduğunuz ülkede bahsin yasal olup olmadığını kontrol edin.
