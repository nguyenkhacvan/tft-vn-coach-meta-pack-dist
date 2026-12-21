# TFT VN Coach — meta pack

Kênh tải cho app, cập nhật mỗi 6 giờ bằng GitHub Actions.

- Manifest: https://github.com/nguyenkhacvan/tft-vn-coach-meta-pack-dist/releases/latest/download/manifest.json
- Pack: https://github.com/nguyenkhacvan/tft-vn-coach-meta-pack-dist/releases/latest/download/full-pack.json

App tải manifest trước, kiểm SHA-256/schema/patch/`min_app_version`,
rồi tải pack vào thư mục tạm và swap ngoài trận. Lỗi verify thì giữ
pack cũ.
