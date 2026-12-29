"""Cấu hình Gunicorn. Chỉnh theo máy chủ bằng biến môi trường trong /etc/dms/dms.env."""

import os

# Trên VPS systemd giữ socket và truyền vào (LISTEN_FDS); giá trị này dùng khi chạy tay.
bind = os.environ.get("GUNICORN_BIND", "127.0.0.1:8000")

# Ứng dụng chủ yếu chờ CSDL (I/O) nên dùng worker có nhiều luồng.
worker_class = "gthread"
workers = int(os.environ.get("WEB_CONCURRENCY") or min((os.cpu_count() or 1) * 2 + 1, 9))
threads = int(os.environ.get("GUNICORN_THREADS") or 4)
# Mỗi luồng dùng tối đa 1 kết nối CSDL: workers * threads phải nhỏ hơn max_connections
# của PostgreSQL (mặc định 100).

preload_app = True  # nạp mã một lần rồi fork: tiết kiệm RAM; kết nối CSDL chỉ mở sau khi fork
timeout = 60
graceful_timeout = 30
keepalive = 5

# Thay worker định kỳ để rò rỉ bộ nhớ (nếu có) không tích tụ; jitter tránh thay cùng lúc.
max_requests = 2000
max_requests_jitter = 200

worker_tmp_dir = "/dev/shm"  # heartbeat trên RAM, không bị nghẽn khi đĩa chậm
control_socket_disable = True

accesslog = "-"
errorlog = "-"
access_log_format = '%({x-forwarded-for}i)s "%(m)s %(U)s" %(s)s %(b)s %(M)sms'
