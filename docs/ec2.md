# Triển khai LumaDesk trên một máy EC2

Hướng dẫn này dùng Ubuntu Server 24.04 LTS x86_64. Một Docker image chạy hai tác vụ riêng. Web phục vụ cả frontend và FastAPI. Job chạy bằng systemd timer lúc **07:00 giờ Việt Nam** mỗi ngày, tương ứng 00:00 UTC. Máy cần hoạt động vào thời điểm đó. Nếu lỡ lịch khi máy tắt, `Persistent=true` cho phép chạy bù sau khi bật lại.

## 1. Tạo máy trên AWS

Trong **EC2 → Instances → Launch instances**, chọn Ubuntu Server 24.04 LTS, ví dụ `t3.small` và 20 GiB EBS gp3. Đây là cấu hình khởi điểm đề xuất. Chọn subnet có Internet, bật Public IPv4 và tạo SSH key pair định dạng PEM. Lưu key ngoài repo. Kiểm tra phí máy, EBS và IPv4 trước khi tạo.

Trong Security Group, chỉ cho phép TCP 22 từ **My IP**. Giữ outbound để tải package, Docker image và gọi Zendesk, OpenAI qua HTTPS. Không mở cổng 8000. Nếu chỉ nộp daily job, bạn có thể giữ web riêng tư. Xem [hướng dẫn tạo EC2](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/EC2_GetStarted.html) và [quy tắc Security Group](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/security-group-rules-reference.html).

## 2. Chuẩn bị trên Windows

Đợi job local chạy xong, sau đó chỉ dùng EC2 để ghi vào store này. Hai máy dùng hai bản SQLite khác nhau sẽ không biết thay đổi của nhau. Nếu muốn tiếp tục thử nghiệm local, dùng một cặp store và database riêng.

Chạy trong PowerShell ở thư mục dự án. Thay đường dẫn key và IP ví dụ bằng thông tin của bạn. Xác nhận fingerprint SSH của máy mới trước khi truyền file.

```powershell
Set-Location D:\App\optisight
$Key = "$HOME\Downloads\lumadesk.pem"
$Server = "ubuntu@203.0.113.10"
python deploy/ec2/prepare.py
if ($LASTEXITCODE) { throw "Không tạo được gói triển khai" }
ssh -i $Key $Server 'install -d -m 700 ~/lumadesk-incoming'
if ($LASTEXITCODE) { throw "Kiểm tra IP, SSH key và Security Group" }
scp -i $Key data/ec2/app.tar.gz data/ec2/state.db .env "${Server}:lumadesk-incoming/"
if ($LASTEXITCODE) { throw "Chưa chuyển đủ file" }
ssh -i $Key $Server
```

`prepare.py` tạo bản sao nhất quán bằng SQLite Backup API, kiểm tra database khớp với `OPENAI_VECTOR_STORE_ID` và đóng gói code riêng. Lệnh [SCP](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/linux-file-transfer-scp.html) chuyển riêng file `.env` qua SSH. Chỉ dùng file cấu hình của ứng dụng, mỗi dòng có dạng `KEY=value` không có dấu nháy. Không đẩy ba file này lên GitHub. Giữ `ARTICLE_LIMIT=30` nếu muốn tiếp tục đánh giá trên mẫu 30 bài. Để trống sẽ mở rộng sang toàn bộ kho và có thể phát sinh thêm phí.

## 3. Cài lần đầu trên Ubuntu

Chạy trong phiên SSH vừa mở. Các lệnh dưới đây dành cho máy Ubuntu mới. Nếu đã có Docker Engine, bỏ qua cài `docker.io`. Không cài đồng thời hai bản Docker từ Ubuntu và [kho Docker chính thức](https://docs.docker.com/engine/install/ubuntu/).

```bash
set -e
sudo apt-get update
sudo apt-get install -y docker.io curl
cd ~/lumadesk-incoming
sudo install -d -m 700 /etc/lumadesk /var/lib/lumadesk
sudo test ! -e /var/lib/lumadesk/state.db || { echo 'Đã có database. Dùng mục cập nhật.'; exit 1; }
sudo install -m 600 .env /etc/lumadesk/app.env
sudo install -m 600 state.db /var/lib/lumadesk/state.db
rm -- .env state.db
mkdir -p ~/lumadesk
tar -xzf app.tar.gz -C ~/lumadesk
cd ~/lumadesk
sudo bash deploy/ec2/install.sh
```

Installer build image, đối chiếu ID kho với SQLite ở chế độ chỉ đọc và khởi động web. Khi `/health` phản hồi, installer bật timer. Database, Markdown và nhật ký nằm trên ổ đĩa máy chủ tại `/var/lib/lumadesk`. Job luôn ghi vào `/data/state.db` trong container. Sao lưu thư mục này trước khi thay máy hoặc terminate instance. Không đưa key vào image hay unit systemd.

## 4. Kiểm tra và lấy bằng chứng

Trên Ubuntu, chạy job thủ công qua chính service đã đặt lịch. Lệnh start đợi đến khi job kết thúc. Nếu giữ đúng snapshot và nguồn không đổi, kết quả dự kiến là 30 bài skipped và 0 file uploaded. Bài mới hoặc thay đổi sẽ khiến số liệu khác.

```bash
curl -fsS http://127.0.0.1:8000/health
sudo systemctl is-active lumadesk-web lumadesk-sync.timer
sudo systemctl list-timers lumadesk-sync.timer
sudo systemctl start lumadesk-sync.service
sudo journalctl -u lumadesk-sync.service -n 30 --no-pager
```

Job dạng `oneshot` trở về `inactive` khi thành công. Nếu lỗi, xem journal, kiểm tra `/etc/lumadesk/app.env` và kết nối mạng. Nhật ký lỗi web nằm ở `sudo journalctl -u lumadesk-web -n 50 --no-pager`.

Sau lần chạy theo lịch, xuất log thật trên EC2. Đoạn này bỏ store ID và chỉ lấy các trường cần thiết. Kiểm tra giờ chạy bằng journal trước khi dùng làm bằng chứng.

```bash
sudo python3 - <<'PY' > ~/ec2-run.json
import json
from pathlib import Path
row = json.loads(Path("/var/lib/lumadesk/state.runs.jsonl").read_text().splitlines()[-1])
fields = "started finished status tokenizer articles_processed added updated skipped failed files_uploaded files_indexed chunks_submitted chunks_estimated"
print(json.dumps({k: row.get(k) for k in fields.split()}, indent=2))
PY
systemctl list-timers lumadesk-sync.timer --no-pager > ~/ec2-timer.txt
cat ~/ec2-run.json
```

Trong cửa sổ PowerShell khác có cùng `$Key` và `$Server`, tải hai file về, kiểm tra trước khi thêm link vào README. Để truy cập UI riêng tư, giữ phiên SSH tunnel mở và truy cập [localhost:8080](http://localhost:8080).

```powershell
scp -i $Key "${Server}:ec2-run.json" "${Server}:ec2-timer.txt" docs/evidence/
ssh -i $Key -N -L 8080:127.0.0.1:8000 $Server
```

## 5. Public demo nếu cần

Trỏ DNS tên miền tới IP ổn định của máy, mở inbound TCP 80 và 443, rồi [cài Caddy](https://caddyserver.com/docs/install#debian-ubuntu-raspbian). Trên máy mới, cấu hình site trong `/etc/caddy/Caddyfile` như sau với tên miền thật, sau đó chạy `sudo systemctl reload caddy`. Caddy [cấp HTTPS và chuyển tiếp](https://caddyserver.com/docs/quick-starts/reverse-proxy) tới web local.

```caddyfile
chat.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

Chat public dùng ngân sách OpenAI của bạn. Giới hạn quyền truy cập demo nếu cần và theo dõi chi phí. Giữ SSH giới hạn theo IP.

## 6. Cập nhật và tạm dừng

Khi sửa code, chạy lại `python deploy/ec2/prepare.py` rồi chỉ chuyển archive. **Không ghi đè database EC2 bằng snapshot local cũ.**

```powershell
scp -i $Key data/ec2/app.tar.gz "${Server}:lumadesk-incoming/"
ssh -i $Key $Server 'cd ~/lumadesk && tar -xzf ~/lumadesk-incoming/app.tar.gz && sudo bash deploy/ec2/install.sh'
```

Khi đổi key, sửa `sudoedit /etc/lumadesk/app.env` và chạy `sudo systemctl restart lumadesk-web`. Job đọc lại file ở lượt kế tiếp. Dùng `sudo systemctl disable --now lumadesk-sync.timer` để ngừng lịch mới. Job đang chạy vẫn tiếp tục. Bật lại bằng `sudo systemctl enable --now lumadesk-sync.timer`.
