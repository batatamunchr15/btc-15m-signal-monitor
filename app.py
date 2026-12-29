import math
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from flask import Flask, jsonify, render_template_string

app = Flask(__name__)

COINBASE = "https://api.exchange.coinbase.com"
KALSHI = "https://external-api.kalshi.com/trade-api/v2"
SERIES = "KXBTC15M"
MIN_EV = 0.03
MIN_EDGE = 0.04

def get_json(url):
    req = Request(url, headers={"User-Agent":"BTC15mSignalWeb/1.0", "Accept":"application/json"})
    with urlopen(req, timeout=12) as response:
        import json
        return json.loads(response.read().decode())

def spot_price():
    return float(get_json(COINBASE + "/products/BTC-USD/ticker")["price"])

def candle_closes():
    rows = get_json(COINBASE + "/products/BTC-USD/candles?" + urlencode({"granularity":60}))
    return [float(r[4]) for r in sorted(rows, key=lambda r:r[0])[-61:]]

def markets():
    data = get_json(KALSHI + "/markets?" + urlencode({"series_ticker":SERIES,"status":"open","limit":100}))
    return data.get("markets", data.get("data", []))

def norm_cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))

def as_float(v):
    try: return float(v) if v is not None else None
    except (TypeError, ValueError): return None

def fee_estimate(p):
    # Illustrative fee approximation only; validate current platform/contract fee.
    return 0.07 * p * (1-p)

def parse_market(m):
    strike = as_float(m.get("floor_strike") or m.get("strike"))
    yes = as_float(m.get("yes_ask_dollars"))
    no = as_float(m.get("no_ask_dollars"))
    if yes is None and m.get("yes_ask") is not None: yes = float(m["yes_ask"])/100
    if no is None and m.get("no_ask") is not None: no = float(m["no_ask"])/100
    expiry = m.get("close_time") or m.get("expiration_time")
    try:
        dt = datetime.fromisoformat(expiry.replace("Z","+00:00"))
        seconds = max(0, (dt-datetime.now(timezone.utc)).total_seconds())
    except Exception:
        seconds = None
    return strike, yes, no, seconds, m.get("ticker",""), m.get("title",m.get("ticker",""))

def estimate_probability_yes(spot, strike, seconds, closes):
    returns = [math.log(b/a) for a,b in zip(closes[:-1],closes[1:]) if a>0 and b>0]
    if len(returns)<10 or seconds is None or seconds<=0: return None
    avg=sum(returns)/len(returns)
    variance=sum((x-avg)**2 for x in returns)/max(1,len(returns)-1)
    sigma=math.sqrt(max(variance,1e-12)/60)
    denominator=sigma*math.sqrt(seconds)
    if denominator<=0: return 1.0 if spot>=strike else 0.0
    p=norm_cdf(math.log(spot/strike)/denominator)
    return max(.001,min(.999,p))

def evaluate(m, spot, closes):
    strike, yes_ask, no_ask, seconds, ticker, title = parse_market(m)
    result={"ticker":ticker,"title":title,"strike":strike,"yes_ask":yes_ask,"no_ask":no_ask}
    if strike is None or seconds is None:
        result.update(signal="NO TRADE",reason="Missing strike or expiry")
        return result
    py=estimate_probability_yes(spot,strike,seconds,closes)
    if py is None:
        result.update(signal="NO TRADE",reason="Insufficient candle data")
        return result
    pn=1-py
    choices=[]
    for label,p,ask in (("TAKE YES",py,yes_ask),("TAKE NO",pn,no_ask)):
        if ask is not None and .05<=ask<=.95:
            choices.append((p-ask-fee_estimate(ask),p-ask,label))
    choices.sort(reverse=True)
    result.update(p_yes=py,p_no=pn,seconds_left=seconds,spot=spot)
    if choices and choices[0][0]>=MIN_EV and choices[0][1]>=MIN_EDGE:
        ev,edge,label=choices[0]
        result.update(signal=label,ev=ev,edge=edge,reason="Model estimate clears prototype thresholds")
    else:
        result.update(signal="NO TRADE",ev=choices[0][0] if choices else None,
                      reason="Estimated edge below thresholds")
    return result

PAGE = r"""<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="apple-mobile-web-app-capable" content="yes"><title>BTC 15m Signals</title>
<style>
*{box-sizing:border-box}body{font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Arial;background:#10151d;color:#edf2f7;margin:0;padding:16px}
main{max-width:900px;margin:auto}.muted{color:#9aa8b8;font-size:13px}.top{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
h1{font-size:22px;margin:6px 0}.price{font-size:25px;font-weight:750}button{border:0;border-radius:12px;background:#315ee8;color:white;font-weight:700;padding:12px 16px;font-size:15px}
.panel,.card{background:#1b2430;border:1px solid #2b3746;border-radius:16px;padding:14px;margin:12px 0}.banner{text-align:center;font-weight:800;font-size:22px;padding:17px;border-radius:14px;background:#46361b;color:#ffd58b}
.yes{background:#153b2a;color:#7df0a9}.no{background:#172f52;color:#9cc6ff}.row{display:flex;justify-content:space-between;gap:12px;padding:5px 0}.small{font-size:12px;color:#a6b3c2;line-height:1.45}
@media(min-width:650px){.cards{display:grid;grid-template-columns:1fr 1fr;gap:10px}.card{margin:0}}
</style></head><body><main><div class="top"><div><h1>BTC 15-Minute Signals</h1><div class="muted">Cloud dashboard • Paper signals only</div></div><button onclick="load()">Refresh</button></div>
<div class="panel"><div class="muted">BTC-USD spot</div><div class="price" id="spot">Loading…</div><div class="muted" id="updated">Fetching…</div></div>
<div id="banner" class="banner">NO TRADE — awaiting data</div><div id="cards" class="cards"></div>
<div class="panel small">Experimental model; not validated for profitability. This implementation reads Coinbase BTC spot/candles and public Kalshi KXBTC15M quotes as a proxy. Confirm exact Coinbase contract, strike, settlement terms and current fees. Signals only; no order execution. Render free service may sleep when idle.</div></main>
<script>
async function load(){document.getElementById('updated').textContent='Refreshing…';try{let r=await fetch('/api/signals');if(!r.ok)throw Error('HTTP '+r.status);let d=await r.json();
document.getElementById('spot').textContent='$'+Number(d.spot).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});document.getElementById('updated').textContent='Updated '+d.updated+' • '+d.markets.length+' markets';
let pick=d.markets.find(x=>x.signal==='TAKE YES'||x.signal==='TAKE NO'),b=document.getElementById('banner');b.className='banner '+(pick?(pick.signal==='TAKE YES'?'yes':'no'):'');b.textContent=pick?pick.signal+' • model YES '+(pick.p_yes*100).toFixed(1)+'%':'NO TRADE — no modeled edge';
let out=document.getElementById('cards');out.innerHTML='';d.markets.forEach(m=>{let el=document.createElement('div');el.className='card';let sig=m.signal==='TAKE YES'?'yes':m.signal==='TAKE NO'?'no':'';
el.innerHTML='<div class="row"><strong>'+esc(m.title||m.ticker)+'</strong><b class="'+sig+'">'+esc(m.signal)+'</b></div>'+
'<div class="row"><span class="muted">Strike / target</span><b>'+(m.strike==null?'—':'$'+Number(m.strike).toLocaleString())+'</b></div>'+
'<div class="row"><span class="muted">YES / NO ask</span><b>'+fmt(m.yes_ask)+' / '+fmt(m.no_ask)+'</b></div>'+
'<div class="row"><span class="muted">Model YES / NO</span><b>'+(m.p_yes==null?'—':(m.p_yes*100).toFixed(1)+'% / '+(m.p_no*100).toFixed(1)+'%')+'</b></div>'+
'<div class="row"><span class="muted">Estimated EV</span><b>'+(m.ev==null?'—':'$'+m.ev.toFixed(3))+'</b></div><div class="small">'+esc(m.reason||'')+'</div>';out.appendChild(el);});
}catch(e){document.getElementById('updated').textContent='Error: '+e.message}}
function fmt(x){return x==null?'—':'$'+Number(x).toFixed(2)}function esc(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
load();setInterval(load,15000);
</script></body></html>"""

@app.get("/")
def home():
    return render_template_string(PAGE)

@app.get("/api/signals")
def api_signals():
    try:
        spot=spot_price()
        closes=candle_closes()
        items=[evaluate(m,spot,closes) for m in markets()]
        items.sort(key=lambda x:(x.get("signal")=="NO TRADE",-(x.get("ev") or -1)))
        return jsonify({"spot":spot,"updated":datetime.now().strftime("%Y-%m-%d %H:%M:%S"),"markets":items})
    except Exception as exc:
        return jsonify({"error":str(exc)}),502

if __name__=="__main__":
    app.run(host="0.0.0.0",port=10000)
