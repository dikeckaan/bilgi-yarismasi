#!/usr/bin/env bash
# Sistemdeki cloudflared origin sertifikasını kullanarak bilgi.kaandikec.com için
# özel bir tünel oluşturur, DNS CNAME'i açar, config yazar ve cloudflared'i başlatır.
set -uo pipefail
cd "$(dirname "$0")"
CFDIR="$PWD/cloudflared"
NAME="bilgi-kaandikec"
HOST="bilgi.kaandikec.com"
IMG="cloudflare/cloudflared:latest"
CF() { docker run --rm --user root -v "$CFDIR:/etc/cloudflared" "$IMG" tunnel --origincert /etc/cloudflared/cert.pem "$@"; }

mkdir -p "$CFDIR"
[ -f "$CFDIR/cert.pem" ] || cp /home/ubuntu/jitsi-backup/yedek/.cloudflared/cert.pem "$CFDIR/cert.pem"
chmod 600 "$CFDIR/cert.pem"

echo "== 1) Hesap doğrulama (tunnel list) =="
if ! CF list >/tmp/cf_list.txt 2>&1; then cat /tmp/cf_list.txt; echo "HATA: cert ile tünel listelenemedi"; exit 1; fi
cat /tmp/cf_list.txt

echo "== 2) Tünel (varsa kullan, yoksa oluştur): $NAME =="
TID="$(CF list --output json 2>/dev/null | python3 -c 'import sys,json
try: d=json.load(sys.stdin)
except: d=[]
print(next((t["id"] for t in d if t.get("name")=="'"$NAME"'"),""))')"
if [ -z "$TID" ]; then
  CF create "$NAME" 2>&1 | tee /tmp/cf_create.txt
  TID="$(CF list --output json 2>/dev/null | python3 -c 'import sys,json
d=json.load(sys.stdin); print(next((t["id"] for t in d if t.get("name")=="'"$NAME"'"),""))')"
fi
[ -n "$TID" ] || { echo "HATA: tünel ID alınamadı"; exit 1; }
echo "Tunnel ID: $TID"
ls -la "$CFDIR"/"$TID".json 2>/dev/null || { echo "HATA: credentials dosyası yok ($TID.json)"; exit 1; }

echo "== 3) config.yml =="
cat > "$CFDIR/config.yml" <<YML
tunnel: $TID
credentials-file: /etc/cloudflared/$TID.json
no-autoupdate: true
metrics: 0.0.0.0:2000
ingress:
  - hostname: $HOST
    service: http://app:8080
    originRequest:
      connectTimeout: 20s
  - service: http_status:404
YML
cat "$CFDIR/config.yml"

echo "== 4) DNS route ($HOST -> $TID.cfargotunnel.com) =="
CF route dns "$NAME" "$HOST" 2>&1 || echo "(route dns uyarısı: kayıt zaten olabilir ya da zone farklı)"

echo "== 5) cloudflared başlat =="
docker compose up -d cloudflared 2>&1 | tail -4
sleep 8
echo "== 6) Doğrulama =="
docker ps --filter name=bilgi-cloudflared --format '{{.Names}}: {{.Status}}'
docker logs bilgi-cloudflared 2>&1 | grep -iE 'Registered|connErr|error|Connection .* registered|Updated to new configuration' | tail -6
echo "--- https testi ---"
curl -s -o /dev/null -w "DNS/HTTP: %{http_code}\n" --max-time 25 "https://$HOST/healthz" || echo "(henüz yayılmamış olabilir)"
echo "BITTI. Tunnel=$NAME ($TID)  Host=$HOST"
