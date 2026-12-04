The command, for next time

I put this in export_category.py so you can do it again without me:

python export_category.py --city Shillong --category "Salons & Spas"



Server's stopped. To run it yourself:

Backend (from the repo root, Lead Generator/):
uvicorn cockpit.app:app --reload
This serves both the API and the built UI at http://127.0.0.1:8000.



Frontend dev server (optional — only if you're editing UI code and want hot-reload; otherwise the backend already serves the last npm run build):
cd ui
npm run dev
This runs on http://localhost:5173 and proxies /api calls to the backend on :8000, so run both together for live frontend editing.

If you just want to browse the app as-is (no further UI changes), the backend command alone is enough — open http://127.0.0.1:8000/leads once it's up.


.\start-native.cmd

./start-native.cmd

./start-native.cmd

.\.venv\Scripts\python.exe -m uvicorn cockpit.app:app --reload

cd ui
npm run dev