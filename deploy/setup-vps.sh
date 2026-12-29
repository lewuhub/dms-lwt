#!/usr/bin/env bash
# Chuẩn bị VPS Ubuntu 24.04 (chạy lại nhiều lần được, không ghi đè mật khẩu đã tạo):
# Nginx nằm ở máy khác (PROXY_IP); chỉ máy đó được kết nối tới cổng ứng dụng.
#   sudo DOMAIN=dms.example.com PROXY_IP=10.0.0.2 REPO_URL=git@github.com:lewuhub/dms-lwt.git \
#        CI_PUBLIC_KEY="ssh-ed25519 AAAA... github-actions" bash deploy/setup-vps.sh
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "Cần chạy bằng sudo" >&2; exit 1; }
: "${DOMAIN:?Thiếu DOMAIN}" "${PROXY_IP:?Thiếu PROXY_IP}" "${REPO_URL:?Thiếu REPO_URL}" "${CI_PUBLIC_KEY:?Thiếu CI_PUBLIC_KEY}"
[[ "$DOMAIN" =~ ^[A-Za-z0-9.-]+$ ]] || { echo "DOMAIN không hợp lệ" >&2; exit 1; }
[[ "$CI_PUBLIC_KEY" =~ ^ssh-ed25519\ [A-Za-z0-9+/=]+(\ [A-Za-z0-9@._-]+)?$ ]] ||
    { echo "CI_PUBLIC_KEY phải là khoá công khai ed25519 trên một dòng" >&2; exit 1; }
[[ "$PROXY_IP" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || { echo "PROXY_IP phải là IPv4" >&2; exit 1; }
APP_PORT="${APP_PORT:-8000}"
[[ "$APP_PORT" =~ ^[0-9]{4,5}$ ]] || { echo "APP_PORT không hợp lệ" >&2; exit 1; }
here="$(cd "$(dirname "$0")" && pwd)"

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -yq python3-venv git curl openssh-client postgresql
python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' ||
    { echo "Cần Python 3.12+ (Ubuntu 24.04)" >&2; exit 1; }

id dms &>/dev/null || useradd --system --shell /usr/sbin/nologin --home-dir /nonexistent dms
id deploy &>/dev/null || useradd --create-home --shell /bin/bash deploy
install -d -o deploy -g deploy -m 755 /opt/dms /opt/dms/releases
install -d -m 755 /etc/dms

# CSDL: dms_owner sở hữu bảng (migration), dms_app chạy ứng dụng và bị RLS ràng buộc.
if [[ ! -f /etc/dms/dms.env || ! -f /etc/dms/migrate.env ]]; then
    owner_pw="$(openssl rand -hex 24)"
    app_pw="$(openssl rand -hex 24)"
    for role in dms_owner dms_app; do
        found="$(runuser -u postgres -- psql -qtAc "SELECT 1 FROM pg_roles WHERE rolname='$role'")"
        [[ "$found" == 1 ]] || runuser -u postgres -- createuser "$role"
    done
    runuser -u postgres -- psql -q -v ON_ERROR_STOP=1 <<SQL
ALTER ROLE dms_owner LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD '$owner_pw';
ALTER ROLE dms_app LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD '$app_pw';
SQL
    found="$(runuser -u postgres -- psql -qtAc "SELECT 1 FROM pg_database WHERE datname='dms'")"
    [[ "$found" == 1 ]] || runuser -u postgres -- createdb -O dms_owner -E UTF8 -T template0 dms
    umask 077
    cat >/etc/dms/migrate.env <<ENV
MIGRATION_DATABASE_URL=postgresql+psycopg://dms_owner:$owner_pw@127.0.0.1/dms
ENV
    # Đổi JWT_SECRET sẽ đăng xuất mọi người dùng, nên giữ lại nếu đã có.
    jwt="$(sed -n 's/^JWT_SECRET=//p' /etc/dms/dms.env 2>/dev/null || true)"
    cat >/etc/dms/dms.env <<ENV
DATABASE_URL=postgresql+psycopg://dms_app:$app_pw@127.0.0.1/dms
JWT_SECRET=${jwt:-$(openssl rand -hex 32)}
# WEB_CONCURRENCY=5
# GUNICORN_THREADS=4
ENV
    umask 022
fi
chown root:root /etc/dms/dms.env && chmod 600 /etc/dms/dms.env
chown root:deploy /etc/dms/migrate.env && chmod 640 /etc/dms/migrate.env

printf 'REPO_URL=%q\n' "$REPO_URL" >/opt/dms/repo.env
install -m 755 "$here/dms-deploy" "$here/dms-manage" /usr/local/bin/
install -m 644 "$here/dms.service" "$here/dms.socket" /etc/systemd/system/
echo 'deploy ALL=(root) NOPASSWD: /usr/bin/systemctl restart dms.service' >/etc/sudoers.d/dms
chmod 440 /etc/sudoers.d/dms
visudo -cqf /etc/sudoers.d/dms

# Khoá của GitHub Actions: chỉ chạy được dms-deploy, không có shell, không chuyển tiếp cổng.
install -d -o deploy -g deploy -m 700 /home/deploy/.ssh
auth=/home/deploy/.ssh/authorized_keys
printf 'restrict,command="/usr/local/bin/dms-deploy" %s\n' "$CI_PUBLIC_KEY" >"$auth"
chown deploy:deploy "$auth" && chmod 600 "$auth"

# Khoá để VPS đọc repo riêng tư trên GitHub.
key=/home/deploy/.ssh/id_ed25519
[[ -f $key ]] || runuser -u deploy -- ssh-keygen -q -t ed25519 -N '' -C "dms-vps" -f "$key"
printf 'Host github.com\n    StrictHostKeyChecking accept-new\n' >/home/deploy/.ssh/config
chown deploy:deploy /home/deploy/.ssh/config

# Mở thêm cổng TCP cho máy Nginx. Danh sách IP do systemd chặn ở mức nhân, không cần sửa
# tường lửa nên không có nguy cơ khoá mất SSH.
install -d -m 755 /etc/systemd/system/dms.socket.d
cat >/etc/systemd/system/dms.socket.d/proxy.conf <<UNIT
[Socket]
ListenStream=0.0.0.0:$APP_PORT
IPAddressDeny=any
IPAddressAllow=localhost $PROXY_IP
UNIT

systemctl daemon-reload
systemctl enable dms.socket dms.service
# Socket đang chạy không nhận cấu hình mới nếu dịch vụ còn giữ nó: dừng dịch vụ trước.
was_active=no
systemctl is-active --quiet dms.service && was_active=yes
systemctl stop dms.service dms.socket
systemctl start dms.socket
[[ $was_active == no ]] || systemctl start dms.service

# Cấu hình để chép sang máy Nginx, điền sẵn địa chỉ của máy này.
my_ip="$(ip -4 route get "$PROXY_IP" | sed -n 's/.* src \([0-9.]*\).*/\1/p')"
sed -e "s/__DOMAIN__/$DOMAIN/" -e "s/__UPSTREAM__/$my_ip:$APP_PORT/" \
    "$here/nginx.conf" >/opt/dms/nginx-dms.conf

cat <<MSG

Xong. Ứng dụng nhận kết nối tại $my_ip:$APP_PORT, chỉ từ $PROXY_IP.

Nếu repo ở chế độ riêng tư, thêm khoá sau vào GitHub
(Settings > Deploy keys, KHÔNG bật quyền ghi):

$(cat $key.pub)

Cấu hình cho máy Nginx: /opt/dms/nginx-dms.conf
MSG
