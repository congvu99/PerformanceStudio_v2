# PerformanceStudio_v2

Ứng dụng web dùng để chuyển file sang Markdown.

## Cài đặt

```powershell
cd D:\anonymous\markitdown
py -m venv .venv
.\.venv\Scripts\python -m pip install -e "packages/markitdown[all]"
.\.venv\Scripts\python -m pip install -e "packages/markitdown-web"
```

## Chạy web

```powershell
.\.venv\Scripts\markitdown-web
```

Mở trình duyệt:

```text
http://127.0.0.1:8080
```

## Sử dụng

- Upload file để chuyển sang Markdown
- Nhập đường dẫn file local
- Nhập URL cần chuyển đổi
- Copy hoặc tải file Markdown sau khi chuyển đổi
