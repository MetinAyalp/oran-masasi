#!/bin/bash
# Oran Masası — Mac başlatıcısı. Çift tıklayınca GitHub'dan en son sürümü alır ve uygulamayı açar.
cd "$(dirname "$0")" || exit 1
REPO="MetinAyalp/oran-masasi"
URL="http://localhost:8000"
clear
echo "Oran Masası başlatılıyor…"

uyari() {
  osascript -e "display dialog \"$1\" with title \"Oran Masası\" buttons {\"Tamam\"} default button 1 with icon caution" >/dev/null 2>&1
}
tarayici_ac() {
  open -a "Google Chrome" "$URL" 2>/dev/null || open "$URL"
}

# ---------------------------------------------------------------- otomatik güncelleme
guncelle() {
  local sha tmp
  sha=$(curl -fsS --max-time 8 "https://api.github.com/repos/$REPO/commits/main" 2>/dev/null \
        | grep -m1 '"sha"' | sed -E 's/.*"sha": *"([0-9a-f]+)".*/\1/')
  if [ -z "$sha" ]; then
    echo "Güncelleme kontrol edilemedi (internet yok olabilir). Mevcut sürüm açılıyor."
    return
  fi
  if [ -f .surum ] && [ "$(cat .surum)" = "$sha" ]; then
    echo "En son sürüm kullanılıyor."
    return
  fi
  echo "Yeni sürüm indiriliyor…"
  tmp=$(mktemp -d)
  if curl -fsSL --max-time 60 "https://codeload.github.com/$REPO/zip/refs/heads/main" -o "$tmp/s.zip" \
     && unzip -q "$tmp/s.zip" -d "$tmp" ; then
    local src
    src=$(find "$tmp" -mindepth 1 -maxdepth 1 -type d | head -1)
    if [ -d "$src/app" ] && [ -d "$src/static" ]; then
      local eski_req=""
      [ -f requirements.txt ] && eski_req=$(cat requirements.txt)
      rm -rf app static tests
      cp -R "$src/app" "$src/static" .
      [ -d "$src/tests" ] && cp -R "$src/tests" .
      for f in requirements.txt README.md .env.example .gitignore; do [ -f "$src/$f" ] && cp "$src/$f" .; done
      # başlatıcının kendisi: yeni dosyayı yanına yazıp yer değiştir (çalışan kopya bozulmaz)
      if [ -f "$src/Oran Masası Başlat.command" ]; then
        cp "$src/Oran Masası Başlat.command" ".baslat.yeni" && chmod +x ".baslat.yeni" && mv -f ".baslat.yeni" "Oran Masası Başlat.command"
      fi
      echo "$sha" > .surum
      [ "$eski_req" != "$(cat requirements.txt)" ] && rm -rf .venv
      echo "Güncellendi."
    else
      echo "İndirilen sürüm eksik görünüyor, mevcut sürüm açılıyor."
    fi
  else
    echo "Yeni sürüm indirilemedi, mevcut sürüm açılıyor."
  fi
  rm -rf "$tmp"
}

guncelle

# Zaten çalışan bir Oran Masası varsa: bu klasörün en son sürümü değilse kapatıp yenisini başlat
DURUM=$(curl -s --max-time 3 "$URL/api/status" 2>/dev/null)
if [ -n "$DURUM" ]; then
  SURUM=$(cat .surum 2>/dev/null || echo yerel)
  if echo "$DURUM" | grep -qF "\"root\":\"$PWD\"" && echo "$DURUM" | grep -qF "\"version\":\"$SURUM\""; then
    echo "Uygulama zaten çalışıyor, Chrome'da açılıyor."
    tarayici_ac
    exit 0
  fi
  echo "Eski bir Oran Masası çalışıyor; kapatılıp yeni sürüm başlatılıyor…"
  lsof -ti tcp:8000 -sTCP:LISTEN 2>/dev/null | xargs kill 2>/dev/null
  for i in $(seq 1 20); do curl -s -o /dev/null "$URL/api/status" || break; sleep 0.3; done
fi

# ---------------------------------------------------------------- Python
PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "Python 3.10 veya üstü bulunamadı."
  uyari "Python 3 kurulu değil. Açılacak sayfadan 'Download Python' düğmesiyle indirip kurun, sonra bu dosyaya tekrar çift tıklayın."
  open "https://www.python.org/downloads/macos/"
  exit 1
fi

if [ ! -x .venv/bin/python ]; then
  echo "Kurulum yapılıyor (1-2 dakika sürebilir)…"
  "$PY" -m venv .venv && .venv/bin/pip install -q --upgrade pip && .venv/bin/pip install -q -r requirements.txt
  if [ $? -ne 0 ]; then
    rm -rf .venv
    uyari "Kurulum tamamlanamadı. İnternet bağlantınızı kontrol edip tekrar deneyin."
    exit 1
  fi
fi

( for i in $(seq 1 40); do
    if curl -s -o /dev/null "$URL/api/status"; then tarayici_ac; exit 0; fi
    sleep 0.5
  done ) &

echo
echo "Oran Masası çalışıyor: $URL"
echo "Kapatmak için bu pencereyi kapatın (ya da Ctrl+C)."
echo
exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
