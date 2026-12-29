Deploy this cloud dashboard FREE on Render (public URL; free service can sleep after idle):

1. Create a GitHub account if you don't have one: https://github.com
2. Create a new repository, e.g. btc-15m-signal-monitor.
3. Upload app.py, requirements.txt, and render.yaml to the repository (do not upload Coinbase keys; this app has no secrets).
4. Sign in to Render: https://render.com
5. New -> Web Service -> connect your GitHub repository.
6. Render should detect render.yaml. Select Free instance if prompted, then deploy.
7. When deployed, open the Render URL on your iPhone in Safari.
8. Safari Share -> Add to Home Screen for an app-like icon.

Free hosting behavior:
- URL is reachable from anywhere, but Render's free web service sleeps after 15 minutes idle and wakes on visit; first load can be delayed.
- This dashboard refreshes data every 15 seconds while the page is open, not in iOS background.
- Free service is not a reliable always-on alert system.

Market/model caveat:
This is a research prototype. It fetches Coinbase BTC spot/candles but uses public Kalshi KXBTC15M market quotes as a proxy; confirm the exact Coinbase contract and its settlement terms, quotes, and current fees. The probability model is a simplistic short-horizon volatility baseline, not trained or validated for profit. It only displays TAKE YES/TAKE NO/NO TRADE; it does not execute trades.
