# Cloud capability probe (2026-12-19)

## A. Repository
- remote: origin https://github.com/koji-usui/soma-instagram
- branches: main, remotes/origin/main
- log: 0dc55bf README: what this repository is for / c84a5c6 Initial commit
- status: `## main...origin/main` (clean)

## B. Tools
- Python 3.13.18, pip 24.0
- Pillow 13.0.0 installed OK; JPEG save OK
- /usr/bin/google-chrome, /usr/bin/google-chrome-stable present; chromium not on PATH; ~/.cache/ms-playwright absent (Playwright at /opt/pw-browsers); node v22.23.5, npx 10.9.9
- Japanese fonts: unifont_jp, wqy-zenhei, IPAGothic (ipag.ttf); no Noto Sans JP preinstalled
- ImageMagick 6.9.12-98 (convert OK)

## C. Network
1. raw.githubusercontent.com: HTTP 200
2. github.com/google/fonts raw NotoSansJP: HTTP 403 Forbidden (application/json, 736 bytes)
3. fonts.gstatic.com: HTTP 200
4. scontent.cdninstagram.com: 403 (agent proxy: host not allowed)
5. pypi.org: HTTP/2 200

## D. Meta Graph API (v27.0, read only)
- D1 /me, D2 /me/permissions, D3 Toyosu page, D5 Fujimi page, D6 /me/accounts: ALL FAILED with
  `{"error":{"message":"API access blocked.","type":"OAuthException","code":200,"error_subcode":5258005}}`
- D4 content_publishing_limit: NOT RUN (IG_ID could not be obtained because D3 failed)
