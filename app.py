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
    req = Request(url, headers={"User-Agent":"BTC15mSignalWeb/1.1", "Accept":"application/json"})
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

def dollars_or_cents(m, dollars_key, cents_key):
    val=as_float(m.get(dollars_key))
    if val is None and m.get(cents_key) is not None:
        val=float(m[cents_key])/100
    return val

def fee_estimate(p):
    # Illustrative fee approximation only; validate current platform/contract fee.
    return 0.07 * p * (1-p)

def parse_market(m):
    strike = as_float(m.get("floor_strike") or m.get("strike"))
    yes_ask = dollars_or_cents(m,"yes_ask_dollars","yes_ask")
    no_ask = dollars_or_cents(m,"no_ask_dollars","no_ask")
    yes_bid = dollars_or_cents(m,"yes_bid_dollars","yes_bid")
    no_bid = dollars_or_cents(m,"no_bid_dollars","no_bid")
    expiry = m.get("close_time") or m.get("expiration_time")
    try:
        dt = datetime.fromisoformat(expiry.replace("Z","+00:00"))
        seconds = max(0, (dt-datetime.now(timezone.utc)).total_seconds())
    except Exception:
        seconds = None
    return strike, yes_ask, no_ask, yes_bid, no_bid, seconds, m.get("ticker",""), m.get("title",m.get("ticker",""))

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
    strike, yes_ask, no_ask, yes_bid, no_bid, seconds, ticker, title = parse_market(m)
    result={"ticker":ticker,"title":title,"strike":strike,"yes_ask":yes_ask,"no_ask":no_ask,
            "yes_bid":yes_bid,"no_bid":no_bid}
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
<meta name="apple-mobile-web-app-capable" content="yes"><title>BTC 15m Signals + Position Tracker</title>
<style>
*{box-sizing:border-box}body{font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Arial;background:#10151d;color:#edf2f7;margin:0;padding:16px}
main{max-width:900px;margin:auto}.muted{color:#9aa8b8;font-size:13px}.top{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
h1{font-size:22px;margin:6px 0}.price{font-size:25px;font-weight:750}button{border:0;border-radius:12px;background:#315ee8;color:white;font-weight:700;padding:12px 16px;font-size:15px}
button.secondary{background:#455163}button.danger{background:#a53636}.panel,.card{background:#1b2430;border:1px solid #2b3746;border-radius:16px;padding:14px;margin:12px 0}.banner{text-align:center;font-weight:800;font-size:22px;padding:17px;border-radius:14px;background:#46361b;color:#ffd58b}
.yes{background:#153b2a;color:#7df0a9}.no{background:#172f52;color:#9cc6ff}.sell{background:#542626;color:#ffb4b4}.row{display:flex;justify-content:space-between;gap:12px;padding:5px 0}.small{font-size:12px;color:#a6b3c2;line-height:1.45}
label{display:block;color:#a6b3c2;font-size:13px;margin:10px 0 5px}input,select{width:100%;background:#0f141b;color:#edf2f7;border:1px solid #3b4858;border-radius:9px;padding:11px;font-size:16px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}.wide{grid-column:1/-1}.status{font-size:22px;font-weight:800;text-align:center;padding:13px;border-radius:12px;margin:10px 0}
@media(min-width:650px){.cards{display:grid;grid-template-columns:1fr 1fr;gap:10px}.card{margin:0}}
</style></head><body><main>
<div class="top"><div><h1>BTC 15-Minute Signals</h1><div class="muted">Cloud dashboard • Paper position tracker</div></div><button onclick="load()">Refresh</button></div>
<div class="panel"><div class="muted">BTC-USD spot</div><div class="price" id="spot">Loading…</div><div class="muted" id="updated">Fetching…</div></div>
<div id="banner" class="banner">NO TRADE — awaiting data</div>

<section class="panel">
<h2 style="font-size:19px;margin:0 0 5px">My position</h2>
<div class="small">Record a paper position. Selling estimates use the market's bid quote, when available. Position is saved in this browser on this device.</div>
<div class="grid">
<div><label for="side">Contract side</label><select id="side"><option value="YES">YES</option><option value="NO">NO</option></select></div>
<div><label for="ticker">Market</label><select id="ticker"><option value="">Select a market after refresh</option></select></div>
<div><label for="entry">Entry price per contract ($)</label><input id="entry" type="number" min="0.01" max="0.99" step="0.01" placeholder="e.g. 0.62"></div>
<div><label for="qty">Number of contracts</label><input id="qty" type="number" min="1" step="1" placeholder="e.g. 10"></div>
<div><label for="take">Take-profit price ($)</label><input id="take" type="number" min="0.01" max="0.99" step="0.01" placeholder="e.g. 0.80"></div>
<div><label for="stop">Stop-loss price ($)</label><input id="stop" type="number" min="0.01" max="0.99" step="0.01" placeholder="e.g. 0.45"></div>
<div class="wide"><button onclick="savePosition()" style="width:100%">Save / Update Position</button></div>
</div>
<div id="positionStatus" class="status" style="background:#263241;color:#d5e0ed">No position entered</div>
<div id="positionDetails" class="small"></div>
<div class="grid" style="margin-top:10px"><button class="secondary" onclick="clearPosition()">Clear Position</button><button class="secondary" onclick="notifyTest()">Test Alert</button></div>
<div class="small" style="margin-top:9px">Alert: this page can display and optionally sound an alert while open. iOS/Safari may suspend background tabs; this does not guarantee alerts when the phone is locked or app is backgrounded. Cloud host can also sleep. Quotes may be delayed/incomplete; no order execution.</div>
</section>

<div id="cards" class="cards"></div>
<div class="panel small">Experimental model; not validated for profitability. This implementation reads Coinbase BTC spot/candles and public Kalshi KXBTC15M quotes as a proxy. Confirm exact contract, strike, settlement terms and fees. Signals only; no order execution. The position tracker is paper-only.</div></main>
<script>
let latestMarkets=[];
let position=null;
let lastAlertKey='';
const $=id=>document.getElementById(id);
function loadPosition(){try{position=JSON.parse(localStorage.getItem('btc15m_position')||'null');}catch(e){position=null;}
if(position){$('side').value=position.side;$('entry').value=position.entry;$('qty').value=position.qty;$('take').value=position.take||'';$('stop').value=position.stop||'';$('ticker').value=position.ticker||'';}}
function savePosition(){let side=$('side').value,ticker=$('ticker').value,entry=Number($('entry').value),qty=Number($('qty').value),take=Number($('take').value||0),stop=Number($('stop').value||0);
if(!ticker){alert('Choose a market from the Market field. Tap Refresh first if the list is empty.');return;}
if(!(entry>0&&entry<1&&qty>0)){alert('Enter a purchase price between $0.01 and $0.99 and a contract count above zero.');return;}
position={side,ticker,entry,qty,take,stop,savedAt:new Date().toISOString()};localStorage.setItem('btc15m_position',JSON.stringify(position));renderPosition();alert('Paper position saved on this device.');}
function clearPosition(){position=null;localStorage.removeItem('btc15m_position');renderPosition();}
function notifyTest(){if('Notification' in window){if(Notification.permission==='granted'){new Notification('BTC Signals',{body:'Test alert from your position tracker.'});}else if(Notification.permission!=='denied'){Notification.requestPermission().then(p=>{if(p==='granted')new Notification('BTC Signals',{body:'Test alert from your position tracker.'});else alert('Notifications not enabled.');});}else alert('Browser notifications are blocked.');}else alert('Browser notifications are not supported here.');}
function alertExit(msg,key){if(key===lastAlertKey)return;lastAlertKey=key;
if('Notification' in window&&Notification.permission==='granted'){new Notification('BTC position alert',{body:msg});}
else { $('positionStatus').textContent=msg; try{if(navigator.vibrate)navigator.vibrate([250,150,250]);}catch(e){} }}
function renderPosition(){if(!position){$('positionStatus').className='status';$('positionStatus').style.background='#263241';$('positionStatus').style.color='#d5e0ed';$('positionStatus').textContent='No position entered';$('positionDetails').textContent='Enter a paper position above to see estimated P/L and exit status.';return;}
let m=latestMarkets.find(x=>x.ticker===position.ticker);let bid=m?(position.side==='YES'?m.yes_bid:m.no_bid):null;
let status='HOLD — bid unavailable',color='#263241',pnl=null;
if(bid!=null){pnl=(bid-position.entry)*position.qty;let reachedTake=position.take>0&&bid>=position.take;let reachedStop=position.stop>0&&bid<=position.stop;
if(reachedTake){status='SELL — take-profit level reached';color='#153b2a';alertExit(status+' (bid '+fmt(bid)+')',position.ticker+':take');}
else if(reachedStop){status='SELL — stop-loss level reached';color='#542626';alertExit(status+' (bid '+fmt(bid)+')',position.ticker+':stop');}
else {status='HOLD — exit levels not reached';color='#263241';}
}
$('positionStatus').textContent=status;$('positionStatus').style.background=color;$('positionStatus').style.color=(color==='#153b2a'?'#7df0a9':color==='#542626'?'#ffb4b4':'#d5e0ed');
$('positionDetails').innerHTML='<div class="row"><span>Market / side</span><b>'+esc(position.ticker)+' / '+esc(position.side)+'</b></div>'+
'<div class="row"><span>Entry / current bid</span><b>'+fmt(position.entry)+' / '+fmt(bid)+'</b></div>'+
'<div class="row"><span>Contracts / entry cost</span><b>'+position.qty+' / '+fmt(position.entry*position.qty)+'</b></div>'+
'<div class="row"><span>Estimated unrealized P/L</span><b style="color:'+(pnl!==null&&pnl>=0?'#7df0a9':'#ffb4b4')+'">'+(pnl===null?'—':(pnl>=0?'+':'')+fmt(pnl))+'</b></div>'+
'<div class="row"><span>Take-profit / stop-loss</span><b>'+fmt(position.take||null)+' / '+fmt(position.stop||null)+'</b></div>'+
'<div class="small">P/L is before fees and assumes you could sell at the displayed bid; real fills can differ.</div>';
}
async function load(){ $('updated').textContent='Refreshing…';try{let r=await fetch('/api/signals');if(!r.ok)throw Error('HTTP '+r.status);let d=await r.json();
$('spot').textContent='$'+Number(d.spot).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});$('updated').textContent='Updated '+d.updated+' • '+d.markets.length+' markets';latestMarkets=d.markets;
let sel=$('ticker'),old=sel.value;sel.innerHTML='';d.markets.forEach(m=>{let o=document.createElement('option');o.value=m.ticker;o.textContent=(m.title||m.ticker)+' ('+m.ticker+')';sel.appendChild(o);});if(old&&d.markets.some(m=>m.ticker===old))sel.value=old;else if(position&&d.markets.some(m=>m.ticker===position.ticker))sel.value=position.ticker;
let pick=d.markets.find(x=>x.signal==='TAKE YES'||x.signal==='TAKE NO'),b=$('banner');b.className='banner '+(pick?(pick.signal==='TAKE YES'?'yes':'no'):'');b.textContent=pick?pick.signal+' • model YES '+(pick.p_yes*100).toFixed(1)+'%':'NO TRADE — no modeled edge';
let out=$('cards');out.innerHTML='';d.markets.forEach(m=>{let el=document.createElement('div');el.className='card';let sig=m.signal==='TAKE YES'?'yes':m.signal==='TAKE NO'?'no':'';
el.innerHTML='<div class="row"><strong>'+esc(m.title||m.ticker)+'</strong><b class="'+sig+'">'+esc(m.signal)+'</b></div>'+
'<div class="row"><span class="muted">Strike / target</span><b>'+(m.strike==null?'—':'$'+Number(m.strike).toLocaleString())+'</b></div>'+
'<div class="row"><span class="muted">YES ask / bid</span><b>'+fmt(m.yes_ask)+' / '+fmt(m.yes_bid)+'</b></div>'+
'<div class="row"><span class="muted">NO ask / bid</span><b>'+fmt(m.no_ask)+' / '+fmt(m.no_bid)+'</b></div>'+
'<div class="row"><span class="muted">Model YES / NO</span><b>'+(m.p_yes==null?'—':(m.p_yes*100).toFixed(1)+'% / '+(m.p_no*100).toFixed(1)+'%')+'</b></div>'+
'<div class="row"><span class="muted">Estimated EV</span><b>'+(m.ev==null?'—':'$'+m.ev.toFixed(3))+'</b></div><div class="small">'+esc(m.reason||'')+'</div>';out.appendChild(el);});
renderPosition();
}catch(e){$('updated').textContent='Error: '+e.message}}
function fmt(x){return x==null||!Number.isFinite(Number(x))?'—':'$'+Number(x).toFixed(2)}function esc(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
loadPosition();load();setInterval(load,15000);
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
