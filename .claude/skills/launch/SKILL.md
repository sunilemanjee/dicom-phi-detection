---
description: Launch the DICOM PHI Detection demo. Kills any running instance on port 8000, builds the React frontend, and starts the FastAPI backend. Confirms the server is up and prints the URL.
---

Follow these steps exactly in order:

## Step 1 — Kill any existing instance

Run:
```bash
lsof -ti :8000 | xargs kill -9 2>/dev/null; sleep 1; echo "port 8000 cleared"
```

## Step 2 — Launch via start.sh

Run start.sh in the background. It sources credentials, builds the frontend, and starts uvicorn:
```bash
bash /Users/sunilemanjee/Documents/GitHub/dicom-phi-detection/start.sh &
```

Wait 6 seconds for startup, then verify the API is live:
```bash
sleep 6 && curl -s http://localhost:8000/api/images | python3 -c "
import sys, json
try:
    d = json.load(sys.stdin)
    print(f'Demo running — {len(d)} images loaded.')
except Exception as e:
    print('WARNING: API not responding correctly:', e)
"
```

## Step 3 — Report

Tell the user:
- The demo is live at **http://localhost:8000**
- How many images are loaded
- If the API check failed, show the raw response and suggest they check that `variables.env` has valid credentials and that the venv is activated
