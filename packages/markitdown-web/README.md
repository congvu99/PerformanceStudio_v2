# MarkItDown Web

`markitdown-web` provides a local browser interface for converting files, local paths, and URLs to Markdown with MarkItDown.

> Important: run this app on `127.0.0.1` unless you fully understand the security implications. Local path conversion runs with the file permissions of the user running the server.

## Install

From the repository root:

```bash
pip install -e "packages/markitdown[all]"
pip install -e "packages/markitdown-web"
```

## Run

```bash
markitdown-web
```

Then open <http://127.0.0.1:8080>.

## Features

- Upload a file and convert it to Markdown
- Convert from a local file path
- Convert from a URL
- Preview, copy, and download the Markdown output
- Set extension, MIME type, charset, plugin, and data URI options
- Save local-path conversions directly to a server-side output path
