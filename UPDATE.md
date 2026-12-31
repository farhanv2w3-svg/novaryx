# NOVARYX live fix 2

This update makes provider errors clear and adds a diagnostic script.

What changed:
- The red box on New Project now shows the real reason for each provider:
  HTTP status, short meaning (for example "401 invalid key", "429 quota used",
  "timeout", "network unreachable", "ssl/certificate error") and a short piece
  of the provider message. Keys are redacted.
- Classification is no longer a catch-all "transient". A 401, 404, 429, timeout
  and network error each get their own type and status.
- A deterministic 400/422 error is not retried on the same provider.
- Added `backend/diagnose.py` to test Gemini, Groq and OpenRouter directly.

## Steps for Windows

1. Stop the server. Go to its terminal window and press `Ctrl+C`.
2. Copy the `backend` folder from this zip into your project folder.
3. Choose **Replace the files in the destination**. Keep your own `.env`.
   This zip has no `.env`, no database and no frontend files.
4. Start the server again from the `backend` folder:

   ```
   .venv\Scripts\uvicorn app.main:app --port 3000
   ```

5. Open a second terminal in the `backend` folder and run:

   ```
   .venv\Scripts\python diagnose.py
   ```

6. Copy the **Summary table** from the output and send it back.
7. In the browser, refresh the page (`F5`) and try **New Project** again.

## Notes

- You do not need to rebuild the frontend. Only backend files changed.
- The diagnostic script does not touch the database and does not print keys.
- If a provider is rate limited (HTTP 429), the table will show it plainly.
  Wait and try again later, or use the other providers.
