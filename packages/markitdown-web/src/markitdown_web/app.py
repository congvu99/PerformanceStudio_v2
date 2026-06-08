from __future__ import annotations

import os
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from markitdown import MarkItDown
from markitdown._stream_info import StreamInfo
from pydantic import BaseModel, Field


SUPPORTED_FORMATS = [
    ".pdf",
    ".docx",
    ".pptx",
    ".xlsx",
    ".xls",
    ".html",
    ".csv",
    ".json",
    ".jsonl",
    ".xml",
    ".zip",
    ".epub",
    ".jpg",
    ".jpeg",
    ".png",
    ".mp3",
    ".wav",
    ".m4a",
    ".msg",
    ".ipynb",
    ".txt",
]


@dataclass
class ConversionRecord:
    id: str
    source_name: str
    output_path: Path
    created_at: float
    mode: str
    size_bytes: int


class PathConversionRequest(BaseModel):
    path: str = Field(min_length=1)
    output_path: str | None = None
    extension: str | None = None
    mime_type: str | None = None
    charset: str | None = None
    use_plugins: bool = False
    keep_data_uris: bool = False


class UrlConversionRequest(BaseModel):
    url: str = Field(min_length=1)
    extension: str | None = None
    mime_type: str | None = None
    charset: str | None = None
    use_plugins: bool = False
    keep_data_uris: bool = False


def create_app() -> FastAPI:
    app = FastAPI(title="MarkItDown Web", version="0.1.0")
    app.state.records: dict[str, ConversionRecord] = {}
    app.state.output_dir = Path(tempfile.gettempdir()) / "markitdown-web"
    app.state.output_dir.mkdir(parents=True, exist_ok=True)

    @app.get("/", response_class=HTMLResponse)
    async def index() -> HTMLResponse:
        return HTMLResponse(_INDEX_HTML)

    @app.get("/api/formats")
    async def formats() -> dict[str, list[str]]:
        return {"formats": SUPPORTED_FORMATS}

    @app.post("/api/convert/upload")
    async def convert_upload(
        file: Annotated[UploadFile, File()],
        extension: Annotated[str | None, Form()] = None,
        mime_type: Annotated[str | None, Form()] = None,
        charset: Annotated[str | None, Form()] = None,
        use_plugins: Annotated[bool, Form()] = False,
        keep_data_uris: Annotated[bool, Form()] = False,
    ) -> JSONResponse:
        source_name = file.filename or "uploaded-file"
        stream_info = _stream_info(
            extension=extension or Path(source_name).suffix,
            mime_type=mime_type or file.content_type,
            charset=charset,
            filename=source_name,
        )
        try:
            import io
            content = file.file.read()
            stream = io.BytesIO(content)
            result = MarkItDown(enable_plugins=use_plugins).convert_stream(
                stream,
                stream_info=stream_info,
                keep_data_uris=keep_data_uris,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        return _conversion_response(
            app,
            markdown=result.markdown,
            source_name=source_name,
            mode="upload",
        )

    @app.post("/api/convert/path")
    async def convert_path(payload: PathConversionRequest) -> JSONResponse:
        source_path = Path(payload.path).expanduser()
        if not source_path.exists() or not source_path.is_file():
            raise HTTPException(status_code=404, detail="Input file was not found.")

        stream_info = _stream_info(
            extension=payload.extension or source_path.suffix,
            mime_type=payload.mime_type,
            charset=payload.charset,
            filename=source_path.name,
        )
        try:
            result = MarkItDown(enable_plugins=payload.use_plugins).convert_local(
                source_path,
                stream_info=stream_info,
                keep_data_uris=payload.keep_data_uris,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        saved_output_path = None
        if payload.output_path:
            output_path = Path(payload.output_path).expanduser()
            if output_path.suffix == "":
                output_path = output_path / f"{source_path.stem}.md"
            try:
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_text(result.markdown, encoding="utf-8")
            except OSError as exc:
                raise HTTPException(
                    status_code=400,
                    detail=f"Could not write output file: {exc}",
                ) from exc
            saved_output_path = str(output_path)

        return _conversion_response(
            app,
            markdown=result.markdown,
            source_name=source_path.name,
            mode="path",
            saved_output_path=saved_output_path,
        )

    @app.post("/api/convert/url")
    async def convert_url(payload: UrlConversionRequest) -> JSONResponse:
        stream_info = _stream_info(
            extension=payload.extension,
            mime_type=payload.mime_type,
            charset=payload.charset,
            filename=_filename_from_url(payload.url),
        )
        try:
            result = MarkItDown(enable_plugins=payload.use_plugins).convert_uri(
                payload.url,
                stream_info=stream_info,
                keep_data_uris=payload.keep_data_uris,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        return _conversion_response(
            app,
            markdown=result.markdown,
            source_name=_filename_from_url(payload.url) or "url.md",
            mode="url",
        )

    @app.get("/api/download/{conversion_id}")
    async def download(conversion_id: str) -> FileResponse:
        record = app.state.records.get(conversion_id)
        if record is None or not record.output_path.exists():
            raise HTTPException(status_code=404, detail="Conversion was not found.")
        return FileResponse(
            record.output_path,
            filename=record.output_path.name,
            media_type="text/markdown; charset=utf-8",
        )

    return app


def _stream_info(
    *,
    extension: str | None,
    mime_type: str | None,
    charset: str | None,
    filename: str | None,
) -> StreamInfo:
    normalized_extension = extension.strip() if extension else None
    if normalized_extension and not normalized_extension.startswith("."):
        normalized_extension = f".{normalized_extension}"

    return StreamInfo(
        extension=normalized_extension or None,
        mimetype=mime_type.strip() if mime_type else None,
        charset=charset.strip() if charset else None,
        filename=filename,
    )


def _conversion_response(
    app: FastAPI,
    *,
    markdown: str,
    source_name: str,
    mode: str,
    saved_output_path: str | None = None,
) -> JSONResponse:
    conversion_id = uuid.uuid4().hex
    output_name = f"{Path(source_name).stem or 'conversion'}.md"
    output_path = app.state.output_dir / f"{conversion_id}-{output_name}"
    output_path.write_text(markdown, encoding="utf-8")

    record = ConversionRecord(
        id=conversion_id,
        source_name=source_name,
        output_path=output_path,
        created_at=time.time(),
        mode=mode,
        size_bytes=len(markdown.encode("utf-8")),
    )
    app.state.records[conversion_id] = record

    payload = {
        "id": conversion_id,
        "sourceName": source_name,
        "downloadUrl": f"/api/download/{conversion_id}",
        "markdown": markdown,
        "sizeBytes": record.size_bytes,
        "mode": mode,
    }
    if saved_output_path:
        payload["savedOutputPath"] = saved_output_path

    return JSONResponse(payload)


def _filename_from_url(url: str) -> str | None:
    candidate = url.rstrip("/").split("/")[-1]
    if not candidate or "?" in candidate:
        return None
    return candidate


_INDEX_HTML = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>MarkItDown Web</title>
  <style>
    :root {
      --bg: #f4f6f8;
      --panel: #ffffff;
      --text: #172033;
      --muted: #667085;
      --line: #d8dee8;
      --soft-line: #edf1f5;
      --accent: #2563eb;
      --accent-strong: #1d4ed8;
      --danger: #b42318;
      --code: #101828;
      --shadow: 0 16px 36px rgba(16, 24, 40, 0.08);
    }
    * { box-sizing: border-box; }
    html, body { min-height: 100%; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      letter-spacing: 0;
      overflow: hidden;
    }
    header {
      border-bottom: 1px solid var(--line);
      background: rgba(255, 255, 255, 0.96);
    }
    .topbar {
      max-width: 1440px;
      margin: 0 auto;
      padding: 10px 18px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      min-height: 54px;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 10px;
      font-weight: 700;
      font-size: 18px;
    }
    .mark {
      width: 28px;
      height: 28px;
      border-radius: 6px;
      background: linear-gradient(135deg, #2563eb, #0f766e);
      display: grid;
      place-items: center;
      color: white;
      font-size: 15px;
      font-weight: 800;
    }
    .status {
      color: var(--muted);
      font-size: 13px;
      text-align: right;
    }
    main {
      max-width: 1440px;
      height: calc(100vh - 55px);
      margin: 0 auto;
      padding: 14px 18px;
      display: grid;
      grid-template-columns: minmax(310px, 380px) minmax(0, 1fr);
      gap: 14px;
      align-items: stretch;
      overflow: hidden;
    }
    .panel {
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      box-shadow: var(--shadow);
      min-height: 0;
    }
    .controls {
      padding: 14px;
      overflow: auto;
    }
    .tabs {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 4px;
      padding: 3px;
      background: #eef3ff;
      border-radius: 8px;
      margin-bottom: 12px;
    }
    .tab {
      border: 0;
      background: transparent;
      border-radius: 6px;
      padding: 8px 8px;
      color: var(--muted);
      font-weight: 650;
      font-size: 13px;
      cursor: pointer;
      white-space: nowrap;
    }
    .tab.active {
      background: white;
      color: var(--text);
      box-shadow: 0 1px 4px rgba(16, 24, 40, 0.12);
    }
    label {
      display: block;
      color: #344054;
      font-size: 12px;
      font-weight: 650;
      margin: 10px 0 5px;
    }
    input[type="text"], input[type="url"] {
      width: 100%;
      min-height: 36px;
      border: 1px solid var(--line);
      border-radius: 6px;
      padding: 8px 10px;
      color: var(--text);
      font: inherit;
      font-size: 13px;
      background: white;
    }
    input:focus, textarea:focus, button:focus-visible {
      outline: 2px solid rgba(37, 99, 235, 0.22);
      outline-offset: 2px;
    }
    .dropzone {
      border: 1.5px dashed #98a2b3;
      border-radius: 8px;
      min-height: 108px;
      display: grid;
      place-items: center;
      text-align: center;
      padding: 14px;
      color: var(--muted);
      background: #f8fbff;
      cursor: pointer;
    }
    .dropzone.drag {
      border-color: var(--accent);
      background: #eff6ff;
    }
    .dropzone strong {
      display: block;
      color: var(--text);
      margin-bottom: 4px;
      overflow-wrap: anywhere;
    }
    .dropzone span {
      display: block;
      font-size: 12px;
      line-height: 1.35;
    }
    .row {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 8px;
    }
    .options {
      border-top: 1px solid var(--soft-line);
      border-bottom: 1px solid var(--soft-line);
      margin: 12px 0;
      padding: 8px 0;
    }
    .options-title {
      color: var(--text);
      font-size: 13px;
      font-weight: 700;
      margin: 0 0 6px;
    }
    .checks {
      display: grid;
      gap: 7px;
      margin: 10px 0 4px;
    }
    .check {
      display: flex;
      align-items: center;
      gap: 8px;
      color: #344054;
      font-size: 13px;
    }
    .check input {
      width: 16px;
      height: 16px;
      accent-color: var(--accent);
    }
    .actions {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      align-items: center;
    }
    .controls .actions {
      display: grid;
      grid-template-columns: 1fr auto;
      margin-top: 10px;
    }
    button.primary, a.download, button.secondary {
      border: 1px solid transparent;
      border-radius: 6px;
      min-height: 36px;
      padding: 8px 12px;
      font-weight: 700;
      font-size: 13px;
      cursor: pointer;
      text-decoration: none;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
    }
    button.primary {
      background: var(--accent);
      color: white;
    }
    button.primary:hover { background: var(--accent-strong); }
    button.secondary, a.download {
      background: white;
      color: var(--text);
      border-color: var(--line);
    }
    button:disabled {
      opacity: 0.58;
      cursor: not-allowed;
    }
    .preview {
      height: 100%;
      display: grid;
      grid-template-rows: auto 1fr;
      overflow: hidden;
    }
    .preview-head {
      min-height: 58px;
      padding: 10px 14px;
      border-bottom: 1px solid var(--line);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }
    .preview-title {
      min-width: 0;
    }
    .preview-title h1 {
      margin: 0;
      font-size: 16px;
      line-height: 1.25;
    }
    .preview-title p {
      margin: 2px 0 0;
      color: var(--muted);
      font-size: 12px;
      overflow-wrap: anywhere;
    }
    textarea {
      width: 100%;
      height: 100%;
      min-height: 0;
      border: 0;
      resize: none;
      padding: 14px;
      color: var(--code);
      background: #fbfcfe;
      font: 13px/1.5 ui-monospace, SFMono-Regular, Consolas, "Liberation Mono", monospace;
    }
    .error {
      color: var(--danger);
      font-size: 12px;
      margin-top: 8px;
      min-height: 16px;
    }
    .hidden { display: none; }
    @media (max-width: 860px) {
      body {
        overflow: auto;
      }
      main {
        grid-template-columns: 1fr;
        height: auto;
        min-height: calc(100vh - 55px);
        padding: 12px;
        overflow: visible;
      }
      .topbar {
        align-items: flex-start;
        flex-direction: column;
      }
      .status { text-align: left; }
      .row { grid-template-columns: 1fr; }
      .preview { height: 56vh; }
      textarea { min-height: 0; }
    }
  </style>
</head>
<body>
  <header>
    <div class="topbar">
      <div class="brand"><span class="mark">M</span><span>MarkItDown Web</span></div>
      <div class="status" id="status">Ready on local server</div>
    </div>
  </header>
  <main>
    <section class="panel controls">
      <div class="tabs" role="tablist">
        <button class="tab active" type="button" data-mode="upload">Upload</button>
        <button class="tab" type="button" data-mode="path">Path</button>
        <button class="tab" type="button" data-mode="url">URL</button>
      </div>

      <form id="convertForm">
        <div id="uploadMode">
          <label>Source file</label>
          <div class="dropzone" id="dropzone">
            <div>
              <strong id="fileName">Drop file here</strong>
              <span>Click or drag PDF, Office, HTML, image, audio, ZIP, and more</span>
            </div>
          </div>
          <input id="fileInput" type="file" class="hidden" />
        </div>

        <div id="pathMode" class="hidden">
          <label for="pathInput">Input path on this machine</label>
          <input id="pathInput" type="text" placeholder="D:\documents\source.pdf" />
          <label for="outputPathInput">Output path or folder</label>
          <input id="outputPathInput" type="text" placeholder="D:\documents\source.md" />
        </div>

        <div id="urlMode" class="hidden">
          <label for="urlInput">Source URL</label>
          <input id="urlInput" type="url" placeholder="https://example.com/file.pdf" />
        </div>

        <div class="options">
          <p class="options-title">Conversion options</p>
          <div class="row">
            <div>
              <label for="extensionInput">Extension hint</label>
              <input id="extensionInput" type="text" placeholder=".pdf" />
            </div>
            <div>
              <label for="mimeInput">MIME type</label>
              <input id="mimeInput" type="text" placeholder="application/pdf" />
            </div>
          </div>

          <label for="charsetInput">Charset</label>
          <input id="charsetInput" type="text" placeholder="utf-8" />

          <div class="checks">
            <label class="check"><input id="pluginsInput" type="checkbox" /> Enable plugins</label>
            <label class="check"><input id="dataUriInput" type="checkbox" /> Keep data URIs in Markdown</label>
          </div>
        </div>

        <div class="actions">
          <button id="convertButton" class="primary" type="submit">Convert</button>
          <button id="clearButton" class="secondary" type="button">Clear</button>
        </div>
        <div class="error" id="error"></div>
      </form>
    </section>

    <section class="panel preview">
      <div class="preview-head">
        <div class="preview-title">
          <h1>Markdown preview</h1>
          <p id="meta">No conversion yet</p>
        </div>
        <div class="actions">
          <button id="copyButton" class="secondary" type="button" disabled>Copy</button>
          <a id="downloadLink" class="download hidden" href="#">Download .md</a>
        </div>
      </div>
      <textarea id="output" spellcheck="false" placeholder="Converted Markdown will appear here."></textarea>
    </section>
  </main>

  <script>
    const state = { mode: "upload", file: null };
    const tabs = document.querySelectorAll(".tab");
    const uploadMode = document.getElementById("uploadMode");
    const pathMode = document.getElementById("pathMode");
    const urlMode = document.getElementById("urlMode");
    const dropzone = document.getElementById("dropzone");
    const fileInput = document.getElementById("fileInput");
    const fileName = document.getElementById("fileName");
    const form = document.getElementById("convertForm");
    const output = document.getElementById("output");
    const statusEl = document.getElementById("status");
    const errorEl = document.getElementById("error");
    const metaEl = document.getElementById("meta");
    const convertButton = document.getElementById("convertButton");
    const copyButton = document.getElementById("copyButton");
    const clearButton = document.getElementById("clearButton");
    const downloadLink = document.getElementById("downloadLink");

    function setMode(mode) {
      state.mode = mode;
      tabs.forEach(tab => tab.classList.toggle("active", tab.dataset.mode === mode));
      uploadMode.classList.toggle("hidden", mode !== "upload");
      pathMode.classList.toggle("hidden", mode !== "path");
      urlMode.classList.toggle("hidden", mode !== "url");
      errorEl.textContent = "";
    }

    tabs.forEach(tab => tab.addEventListener("click", () => setMode(tab.dataset.mode)));

    dropzone.addEventListener("click", () => fileInput.click());
    dropzone.addEventListener("dragover", event => {
      event.preventDefault();
      dropzone.classList.add("drag");
    });
    dropzone.addEventListener("dragleave", () => dropzone.classList.remove("drag"));
    dropzone.addEventListener("drop", event => {
      event.preventDefault();
      dropzone.classList.remove("drag");
      setFile(event.dataTransfer.files[0]);
    });
    fileInput.addEventListener("change", event => setFile(event.target.files[0]));

    function setFile(file) {
      state.file = file || null;
      fileName.textContent = state.file ? state.file.name : "Drop file here";
    }

    function optionPayload() {
      return {
        extension: document.getElementById("extensionInput").value.trim() || null,
        mime_type: document.getElementById("mimeInput").value.trim() || null,
        charset: document.getElementById("charsetInput").value.trim() || null,
        use_plugins: document.getElementById("pluginsInput").checked,
        keep_data_uris: document.getElementById("dataUriInput").checked,
      };
    }

    form.addEventListener("submit", async event => {
      event.preventDefault();
      errorEl.textContent = "";
      convertButton.disabled = true;
      statusEl.textContent = "Converting...";
      downloadLink.classList.add("hidden");

      try {
        const result = await runConversion();
        output.value = result.markdown || "";
        const saved = result.savedOutputPath ? ` - saved to ${result.savedOutputPath}` : "";
        metaEl.textContent = `${result.sourceName} - ${formatBytes(result.sizeBytes)} - ${result.mode}${saved}`;
        downloadLink.href = result.downloadUrl;
        downloadLink.classList.remove("hidden");
        copyButton.disabled = !output.value;
        statusEl.textContent = "Conversion complete";
      } catch (error) {
        errorEl.textContent = error.message || "Conversion failed.";
        statusEl.textContent = "Conversion failed";
      } finally {
        convertButton.disabled = false;
      }
    });

    async function runConversion() {
      if (state.mode === "upload") {
        if (!state.file) throw new Error("Choose a file to convert.");
        const formData = new FormData();
        formData.append("file", state.file);
        const opts = optionPayload();
        Object.entries(opts).forEach(([key, value]) => {
          if (value !== null) formData.append(key, value);
        });
        return postForm("/api/convert/upload", formData);
      }

      if (state.mode === "path") {
        const payload = {
          ...optionPayload(),
          path: document.getElementById("pathInput").value.trim(),
          output_path: document.getElementById("outputPathInput").value.trim() || null,
        };
        if (!payload.path) throw new Error("Enter an input path.");
        return postJson("/api/convert/path", payload);
      }

      const payload = {
        ...optionPayload(),
        url: document.getElementById("urlInput").value.trim(),
      };
      if (!payload.url) throw new Error("Enter a source URL.");
      return postJson("/api/convert/url", payload);
    }

    async function postForm(url, formData) {
      const response = await fetch(url, { method: "POST", body: formData });
      return parseResponse(response);
    }

    async function postJson(url, payload) {
      const response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      return parseResponse(response);
    }

    async function parseResponse(response) {
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || "Request failed.");
      return data;
    }

    copyButton.addEventListener("click", async () => {
      await navigator.clipboard.writeText(output.value);
      statusEl.textContent = "Copied Markdown";
    });

    clearButton.addEventListener("click", () => {
      output.value = "";
      metaEl.textContent = "No conversion yet";
      errorEl.textContent = "";
      statusEl.textContent = "Ready on local server";
      downloadLink.classList.add("hidden");
      copyButton.disabled = true;
    });

    function formatBytes(value) {
      if (!value) return "0 B";
      const units = ["B", "KB", "MB", "GB"];
      let size = value;
      let unit = 0;
      while (size >= 1024 && unit < units.length - 1) {
        size /= 1024;
        unit += 1;
      }
      return `${size.toFixed(unit === 0 ? 0 : 1)} ${units[unit]}`;
    }
  </script>
</body>
</html>"""
