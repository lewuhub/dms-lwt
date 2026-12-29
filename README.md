# DMS đa công ty (multi-tenant)

API Flask + PostgreSQL, chạy bằng Gunicorn sau Nginx trên Ubuntu 24.04. Mỗi lần đẩy lên `main`,
GitHub Actions chạy test rồi deploy về VPS; bản mới không khoẻ thì tự quay lại bản trước.

## Chạy trên máy phát triển

Cần Python 3.12+ và PostgreSQL 16.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt

# Tạo 2 tài khoản CSDL (một lần), bằng tài khoản quản trị PostgreSQL
psql -U postgres -c "CREATE ROLE dms_owner LOGIN PASSWORD 'doi-mat-khau'" \
                 -c "CREATE ROLE dms_app LOGIN PASSWORD 'doi-mat-khau'" \
                 -c "CREATE DATABASE dms OWNER dms_owner"

cp .env.example .env          # điền JWT_SECRET
set -a; . ./.env; set +a
alembic upgrade head
python -m app.cli create-tenant --slug demo --name "Công ty Demo" --plan basic
flask --app wsgi run --debug  # hoặc: gunicorn wsgi:app
```

Chạy test (dùng PostgreSQL thật, tự tạo CSDL `dms_test` và đặt lại mật khẩu hai tài khoản
`dms_owner`, `dms_app`, nên **không trỏ vào máy chủ thật**):

```bash
TEST_ADMIN_URL=postgresql+psycopg://postgres:postgres@localhost/postgres pytest -q
```

## Đưa lên VPS

**1. Tạo khoá cho GitHub Actions** trên máy của bạn:

```bash
ssh-keygen -t ed25519 -N '' -C github-actions -f dms_ci
```

**2. Cài VPS** (Ubuntu 24.04). Chép mã nguồn lên VPS rồi chạy:

```bash
sudo DOMAIN=dms.congty.vn \
     REPO_URL=git@github.com:lewuhub/dms-lwt.git \
     CI_PUBLIC_KEY="$(cat dms_ci.pub)" \
     bash deploy/setup-vps.sh
```

Script in ra một khoá công khai của VPS. Thêm vào GitHub: **Settings → Deploy keys**, không bật
quyền ghi.

**3. Khai báo trên GitHub**: **Settings → Secrets and variables → Actions**

| Loại | Tên | Giá trị |
|---|---|---|
| Secret | `VPS_HOST` | IP hoặc tên miền VPS |
| Secret | `VPS_SSH_KEY` | nội dung tệp `dms_ci` (khoá riêng) |
| Secret | `VPS_KNOWN_HOSTS` | kết quả `ssh-keyscan -t ed25519 <IP>` (thêm `-p <cổng>` nếu khác 22) |
| Variable | `VPS_PORT` | chỉ khi SSH không dùng cổng 22 |
| Variable | `DEPLOY_ENABLED` | `true` |

Đối chiếu `VPS_KNOWN_HOSTS` với `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` chạy trên VPS.
Xong thì xoá tệp `dms_ci` khỏi máy.

**4. Deploy lần đầu**: đẩy một commit lên `main`, hoặc trên VPS chạy
`sudo -u deploy dms-deploy <mã commit đầy đủ>`.

**5. Tạo công ty đầu tiên và bật HTTPS**:

```bash
sudo -u deploy dms-manage create-tenant --slug demo --name "Công ty Demo" --plan basic
sudo certbot --nginx -d dms.congty.vn
```

Mở cổng 80, 443 và cổng SSH trên tường lửa. Không mở 5432.

## Vận hành

| Việc | Lệnh trên VPS |
|---|---|
| Quay lại bản trước | `sudo -u deploy dms-deploy rollback` |
| Xem log | `journalctl -u dms -f` |
| Đổi số worker | sửa `WEB_CONCURRENCY` trong `/etc/dms/dms.env`, rồi `sudo systemctl restart dms` |

- Mặc định: `CPU × 2 + 1` worker (tối đa 9), mỗi worker 4 luồng. Mỗi luồng giữ tối đa một kết nối
  CSDL, nên `worker × luồng` phải nhỏ hơn `max_connections` của PostgreSQL (100).
- Rollback **không** hoàn tác migration. Migration phải tương thích với bản đang chạy: thêm cột
  trước, xoá cột ở lần deploy sau.
- `dms-deploy`, unit systemd và Nginx được cài một lần. Sửa chúng trong `deploy/` thì chạy lại
  `setup-vps.sh`; riêng Nginx phải sửa tay ở `/etc/nginx/sites-available/dms` vì certbot đã sửa tệp đó.
- Chưa có sao lưu CSDL tự động. Cần đặt trước khi có dữ liệu thật.

## Quy tắc khi thêm tính năng

1. Bảng mới có dữ liệu khách hàng: kế thừa `TenantMixin`, khoá ngoại dùng `tenant_fk()`, và gọi
   `enable_tenant_rls()` trong migration. Test sẽ báo lỗi nếu quên RLS.
2. Endpoint mới: `@require("quyền", plan="advance")`; dữ liệu thuộc đơn vị phải lọc bằng
   `visible_org_units()`.
3. Giá sell-out: chỉ trả về khi có quyền `price.sell_out.view`, kể cả trong báo cáo và tệp xuất.
4. Dữ liệu tạo từ app di động: nhận `client_ref` để gửi lại khi mất mạng không tạo trùng.

## API hiện có (`/api/v1`)

| Endpoint | Quyền |
|---|---|
| `GET /tenants/<slug>/branding` | công khai |
| `POST /auth/login`, `POST /auth/refresh` | công khai |
| `GET /auth/me`, `POST /auth/change-password` | đã đăng nhập |
| `GET, POST /org-units` | `org.view`, `org.manage` |
| `GET, POST /users` | `user.manage` |
| `GET, POST /customers` | `customer.view`, `customer.create` |
| `POST /customers/<id>/review` | `customer.approve` |
| `GET /reports/duplicate-customers` | `customer.report`, gói advance |
| `GET, POST /products` | `product.view`, `product.manage` |
| `GET /products/<id>/convert?qty=&from=&to=` | `product.view` |
| `GET, POST /products/<id>/prices` | `price.view`, `price.manage` |
