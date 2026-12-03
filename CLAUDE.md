# Oran Masası

Futbol oran analizi ve tahmin uygulaması. Kullanıcı Mac kullanıyor, Türkçe konuşuyor, kodlamayla uğraşmak istemiyor; her şey ücretsiz olmalı.

- Sunucu: FastAPI (`app/`), arayüz: düz HTML/CSS/JS (`static/`), testler: `python -m pytest tests`.
- Veri: The Odds API (oranlar, skorlar) + API-Football (puan durumu, sakatlık). Ücretsiz kotalar dar: kredi korumasını (`services._guard`) ve önbellekleri bozmayın.
- Mac başlatıcısı: `Oran Masası Başlat.command`. Her açılışta bu deponun `main` dalından güncelleme indirir; `.env`, `data/`, `cache/`, `.venv/` kullanıcıya aittir, asla depoya girmez.
- Anahtarsız çalışınca demo verisi kullanılır; demo kayıtları `data/demo.db` dosyasındadır.
