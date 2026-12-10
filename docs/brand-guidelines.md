# DTEK brand guidelines

Written from what the code uses today (2026-12-10). Change the values here and in the files named below together.

## Colours

Phone app (indigo, light page). Source: `jarvis-android/app/src/main/assets/www/tokens.css`.
- Main: indigo #4F46E5. Hover or pressed: #4338CA.
- Accents: cyan #0891B2, violet #6D5BF5, amber #D97706.
- Page background: #F4F5FA (also the Android window, status bar and navigation bar colour).
- Launcher icon background: gradient from #766CFA to #3E34C4 at 315 degrees.

Meetings web page (Microsoft Fluent look). Source: `frontend/src/index.css`.
- Main blue: #0078D4. Page background: #F3F2F1. Text: #201F1E. White cards.

Documents and e-mails.
- Quote, invoice and proposal deck use the colour the user sets in the Business screen. Default: #0078D4.

Note: a comment in tokens.css still mentions an older emerald palette; the real values are indigo.

## Logo

- DTEK mark: `dtek-logo.png`, a DTEK logo with an upward arrow. Used in the home-screen cube animation.
- Talkwise icon: `logo-icon.png`, shown as a rounded square (72 px on phone screens, 96 px on larger ones, corner radius 18 to 24 px) with a soft indigo shadow, above the "Talkwise" wordmark.
- Launcher icon: `ic_launcher_bg.xml` (gradient) and `ic_launcher_fg.xml` (foreground drawing).
- Keep clear space around the logo, do not stretch it, and do not recolour it.
- Customers can add their own logo in the Business screen. It appears on their quote, invoice and proposal deck.

## Typography

- Phone app: Segoe UI Variable, then Segoe UI, system font (Roboto on Android), Noto Sans Tamil, Nirmala UI, sans-serif.
- Meetings web page: Segoe UI, Segoe UI Variable Text, system font, Helvetica Neue, Arial. Code: Cascadia Code, Cascadia Mono, Consolas.
- Word and PowerPoint files: Nirmala UI (it has both Tamil and Latin letters).
- E-mails: Segoe UI, Helvetica, Arial.
- No font is downloaded from the internet. Every font is already on the device.

## Language

- Tamil text is written in Tamil script, English in English. Never mix them as Tanglish.

## Tone and layout

- Compact, calm and professional. White and light grey surfaces with one strong colour.
- Pages should fit the screen without scrolling where the existing page already does.
