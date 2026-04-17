## Run As App

Install dependencies:

`pip install -r requirements.txt`

Start the app:

`uvicorn app:app --host 0.0.0.0 --port 8000 --reload`

Open in browser:

`http://localhost:8000`

Available endpoints:

- `GET /` dashboard UI
- `GET /api/health` health check
- `POST /api/backtest` run full 25k-candle backtest on configured symbols
