"""Rule-based research signals. No order placement or leverage."""
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from math import isfinite
import csv

@dataclass(frozen=True)
class Bar:
    time: datetime
    open: float
    high: float
    low: float
    close: float


def parse_time(value):
    d = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if d.tzinfo is None:
        raise ValueError('Timestamp must include timezone')
    return d.astimezone(timezone.utc)


def validate(bars):
    if len(bars) < 65:
        raise ValueError('At least 65 completed bars are required')
    last = None
    for b in bars:
        p = (b.open, b.high, b.low, b.close)
        if b.time.tzinfo is None or not all(isfinite(x) and x > 0 for x in p) or b.low > min(b.open, b.close) or b.high < max(b.open, b.close):
            raise ValueError('Invalid candle')
        if last is not None and b.time <= last:
            raise ValueError('Duplicate or unordered candle')
        last = b.time
    return bars


def read_csv(path):
    with open(path, newline='', encoding='utf-8-sig') as f:
        rows = csv.DictReader(f)
        bars = [Bar(parse_time(r['time']), *(float(r[k]) for k in ('open','high','low','close'))) for r in rows]
    return validate(bars)


def ema(values, n):
    e = sum(values[:n]) / n
    result = [None] * (n - 1) + [e]
    for value in values[n:]:
        e += (value - e) * 2 / (n + 1)
        result.append(e)
    return result


def rsi(values, n=14):
    delta = [b-a for a,b in zip(values,values[1:])]
    gain = sum(max(v,0) for v in delta[:n])/n
    loss = sum(max(-v,0) for v in delta[:n])/n
    def val():
        return 50.0 if gain == loss == 0 else 100.0 if loss == 0 else 100-100/(1+gain/loss)
    out = [None] * n + [val()]
    for d in delta[n:]:
        gain = (gain*(n-1)+max(d,0))/n
        loss = (loss*(n-1)+max(-d,0))/n
        out.append(val())
    return out


def atr(bars, n=14):
    ranges=[bars[0].high-bars[0].low]
    ranges.extend(max(b.high-b.low, abs(b.high-a.close), abs(b.low-a.close)) for a,b in zip(bars,bars[1:]))
    v=sum(ranges[:n])/n
    out=[None]*(n-1)+[v]
    for r in ranges[n:]:
        v=(v*(n-1)+r)/n
        out.append(v)
    return out


def calculate(bars):
    validate(bars)
    closes=[b.close for b in bars]
    return ema(closes,20),ema(closes,50),rsi(closes),atr(bars)


def hypothesis(bars, indicators, i):
    fast, slow, strength, volatility = (v[i] for v in indicators)
    price=bars[i].close
    base=dict(time=bars[i].time.isoformat(), price=price, ema20=fast, ema50=slow, rsi=strength, atr=volatility, side='WAIT', stop=None, target=None)
    if not volatility or not all(v is not None for v in (fast,slow,strength)):
        return base
    if fast > slow and price > fast and 52 <= strength <= 68:
        side=1
    elif fast < slow and price < fast and 32 <= strength <= 48:
        side=-1
    else:
        return base
    stop=price-side*1.5*volatility
    target=price+side*3*volatility
    if min(stop,target) <= 0:
        return base
    return {**base,'side':'BUY' if side==1 else 'SELL','stop':stop,'target':target}


def scan(bars, now=None, interval_seconds=900):
    now=now or datetime.now(timezone.utc)
    indicators=calculate(bars)
    b=bars[-1]
    close_time=b.time+timedelta(seconds=interval_seconds)
    if close_time > now or now-close_time > timedelta(seconds=interval_seconds*2):
        return {**hypothesis(bars,indicators,len(bars)-1),'side':'WAIT','stop':None,'target':None,'reason':'Stale or still-open market data; no current signal.'}
    return {**hypothesis(bars,indicators,len(bars)-1),'reason':'Unvalidated EMA/RSI/ATR research rule; not a prediction or order.'}


def backtest(bars, cost_bps=5, warmup=100):
    """Historical next-open entry; conservative stop-first OHLC resolution; no compounding or leverage."""
    if cost_bps < 0 or not isfinite(cost_bps):
        raise ValueError('Cost must be finite and nonnegative')
    indicators=calculate(bars)
    trades=[]; equity=1.; peak=1.; dd=0.; i=max(warmup,65)
    while i < len(bars)-1:
        s=hypothesis(bars,indicators,i)
        if s['side']=='WAIT':
            i+=1; continue
        side=1 if s['side']=='BUY' else -1
        entry=bars[i+1].open
        risk=s['atr']*1.5
        stop=entry-side*risk; target=entry+side*2*risk
        if min(stop,target)<=0:
            i+=1; continue
        end=min(i+1+16,len(bars)-1); exit_price=bars[end].close; j=end
        for k in range(i+1,end+1):
            b=bars[k]
            stopped=b.low<=stop if side==1 else b.high>=stop
            reached=b.high>=target if side==1 else b.low<=target
            if stopped:
                exit_price=min(stop,b.open) if side==1 else max(stop,b.open); j=k; break
            if reached:
                exit_price=target; j=k; break
        ret=side*(exit_price-entry)/entry-2*cost_bps/10000
        equity+=ret; peak=max(peak,equity); dd=max(dd,(peak-equity)/peak)
        trades.append(ret); i=j+1
    return dict(bars=len(bars), trades=len(trades), wins=sum(x>0 for x in trades), net_pct=round(sum(trades)*100,3), closed_trade_drawdown_pct=round(dd*100,3), win_rate_pct=round(100*sum(x>0 for x in trades)/len(trades),2) if trades else None, cost_bps_per_side=cost_bps)
