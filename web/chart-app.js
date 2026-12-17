(() => {
  "use strict";
  const LW = window.LightweightCharts;
  const $ = (id) => document.getElementById(id);
  if (!LW) {
    window.StockChartPanel = { load: () => { const panel=$("chartPanel"); if(panel){panel.hidden=false; $("chartStatus").textContent="Chart library unavailable. Reload the page and try again."; } } };
    return;
  }
  const state = {symbol:null,rawBars:[],timeframe:"1D",range:"1Y",indicator:"RSI",
    priceChart:null,volumeChart:null,indicatorChart:null,candle:null,volumeSeries:null,
    overlaySeries:[],indicatorSeries:[],cache:new Map(),syncing:false,resizeObserver:null};
  const fmt=(v,d=2)=>v==null||!Number.isFinite(Number(v))?"—":Number(v).toLocaleString("en-IN",{minimumFractionDigits:d,maximumFractionDigits:d});
  const chartOptions=(height)=>({
    autoSize:true,height,
    layout:{background:{type:"solid",color:"#0c1422"},textColor:"#aab7c8",fontFamily:"Inter, system-ui, sans-serif",fontSize:11,attributionLogo:true},
    grid:{vertLines:{color:"#172234"},horzLines:{color:"#172234"}},
    crosshair:{mode:LW.CrosshairMode.Normal,vertLine:{color:"#71839a",width:1,style:LW.LineStyle.Dashed,labelBackgroundColor:"#253449"},horzLine:{color:"#71839a",width:1,style:LW.LineStyle.Dashed,labelBackgroundColor:"#253449"}},
    rightPriceScale:{borderColor:"#26354a",scaleMargins:{top:.08,bottom:.08}},
    timeScale:{borderColor:"#26354a",rightOffset:5,barSpacing:7,timeVisible:false,secondsVisible:false,fixLeftEdge:true},
    handleScroll:{mouseWheel:true,pressedMouseMove:true,horzTouchDrag:true,vertTouchDrag:false},
    handleScale:{axisPressedMouseMove:true,mouseWheel:true,pinch:true}
  });
  function initCharts(){
    if(state.priceChart)return;
    state.priceChart=LW.createChart($("priceChart"),chartOptions(420));
    state.candle=state.priceChart.addSeries(LW.CandlestickSeries,{upColor:"#26a69a",downColor:"#ef5350",borderUpColor:"#26a69a",borderDownColor:"#ef5350",wickUpColor:"#26a69a",wickDownColor:"#ef5350",priceLineVisible:true,lastValueVisible:true});
    state.volumeChart=LW.createChart($("volumeChart"),chartOptions(105));
    state.volumeSeries=state.volumeChart.addSeries(LW.HistogramSeries,{priceFormat:{type:"volume"},priceScaleId:"right",lastValueVisible:false,priceLineVisible:false});
    state.volumeChart._smaSeries=[];
    state.indicatorChart=LW.createChart($("indicatorChart"),chartOptions(175));
    syncTimeRanges();
    state.priceChart.subscribeCrosshairMove((param)=>{
      const item=param&&param.seriesData&&param.seriesData.get(state.candle);
      if(item&&item.open!==undefined)$("chartOhlc").textContent="O "+fmt(item.open)+"  H "+fmt(item.high)+"  L "+fmt(item.low)+"  C "+fmt(item.close);
      else showLastOhlc();
    });
    if(window.ResizeObserver){state.resizeObserver=new ResizeObserver(()=>{if(state.priceChart)state.priceChart.timeScale().fitContent();});state.resizeObserver.observe($("chartPanel"));}
  }
  function syncTimeRanges(){
    const charts=[state.priceChart,state.volumeChart,state.indicatorChart];
    charts.forEach((chart,index)=>chart.timeScale().subscribeVisibleLogicalRangeChange((range)=>{
      if(!range||state.syncing)return;
      state.syncing=true;
      charts.forEach((other,otherIndex)=>{if(otherIndex!==index){try{other.timeScale().setVisibleLogicalRange(range);}catch(_){}}});
      state.syncing=false;
    }));
  }
  function showLastOhlc(){const bars=getVisibleBars(),b=bars[bars.length-1];if(b)$("chartOhlc").textContent="O "+fmt(b.open)+"  H "+fmt(b.high)+"  L "+fmt(b.low)+"  C "+fmt(b.close);}
  function bucketBars(rows,timeframe){
    if(timeframe==="1D")return rows.map(b=>({...b}));
    const groups=new Map();
    for(const b of rows){
      const d=new Date(b.time+"T00:00:00Z");if(!Number.isFinite(d.getTime()))continue;
      let key;
      if(timeframe==="1W"){const delta=(d.getUTCDay()+6)%7;d.setUTCDate(d.getUTCDate()-delta);key=d.toISOString().slice(0,10);}
      else key=d.getUTCFullYear()+"-"+String(d.getUTCMonth()+1).padStart(2,"0")+"-01";
      const item=groups.get(key);
      if(!item)groups.set(key,{time:key,open:b.open,high:b.high,low:b.low,close:b.close,volume:b.volume});
      else{item.high=Math.max(item.high,b.high);item.low=Math.min(item.low,b.low);item.close=b.close;item.volume+=b.volume;}
    }
    return Array.from(groups.values());
  }
  function filterRange(rows){
    if(state.range==="ALL"||!rows.length)return rows;
    const months=state.range==="3M"?3:state.range==="6M"?6:state.range==="1Y"?12:24;
    const last=new Date(rows[rows.length-1].time+"T00:00:00Z"),cutoff=new Date(last);
    cutoff.setUTCMonth(cutoff.getUTCMonth()-months);
    return rows.filter(b=>new Date(b.time+"T00:00:00Z")>=cutoff);
  }
  function ema(values,period){
    const out=Array(values.length).fill(null),k=2/(period+1);let sum=0,count=0,prev=null;
    for(let i=0;i<values.length;i++){const v=values[i];if(v==null||!Number.isFinite(v))continue;
      if(prev===null){sum+=v;count++;if(count===period){prev=sum/period;out[i]=prev;}}
      else{prev=v*k+prev*(1-k);out[i]=prev;}}
    return out;
  }
  function sma(values,period){
    const out=Array(values.length).fill(null);let sum=0;
    for(let i=0;i<values.length;i++){sum+=values[i]??0;if(i>=period)sum-=values[i-period]??0;if(i>=period-1)out[i]=sum/period;}
    return out;
  }
  function rsi(values,period=14){
    const out=Array(values.length).fill(null);if(values.length<=period)return out;
    let gain=0,loss=0;for(let i=1;i<=period;i++){const d=values[i]-values[i-1];gain+=Math.max(d,0);loss+=Math.max(-d,0);}
    let ag=gain/period,al=loss/period;const value=()=>al===0?100:ag===0?0:100-100/(1+ag/al);out[period]=value();
    for(let i=period+1;i<values.length;i++){const d=values[i]-values[i-1];ag=(ag*(period-1)+Math.max(d,0))/period;al=(al*(period-1)+Math.max(-d,0))/period;out[i]=value();}
    return out;
  }
  function atrAndDmi(bars,period=14){
    const n=bars.length,tr=Array(n).fill(null),pdm=Array(n).fill(null),mdm=Array(n).fill(null);
    for(let i=1;i<n;i++){const p=bars[i-1],b=bars[i];tr[i]=Math.max(b.high-b.low,Math.abs(b.high-p.close),Math.abs(b.low-p.close));const up=b.high-p.high,down=p.low-b.low;pdm[i]=up>down&&up>0?up:0;mdm[i]=down>up&&down>0?down:0;}
    function wilder(values){const out=Array(n).fill(null);let sum=0,count=0,prev=null;for(let i=0;i<n;i++){if(values[i]==null)continue;if(prev===null){sum+=values[i];count++;if(count===period){prev=sum/period;out[i]=prev;}}else{prev=(prev*(period-1)+values[i])/period;out[i]=prev;}}return out;}
    const atr=wilder(tr),sp=wilder(pdm),sm=wilder(mdm),plus=Array(n).fill(null),minus=Array(n).fill(null),dx=Array(n).fill(null);
    for(let i=0;i<n;i++)if(atr[i]!=null&&atr[i]!==0){plus[i]=100*sp[i]/atr[i];minus[i]=100*sm[i]/atr[i];const denom=plus[i]+minus[i];if(denom)dx[i]=100*Math.abs(plus[i]-minus[i])/denom;}
    return{atr,plus,minus,adx:wilder(dx)};
  }
  function macd(values){const a=ema(values,12),b=ema(values,26),line=values.map((_,i)=>a[i]==null||b[i]==null?null:a[i]-b[i]),signal=ema(line,9),hist=line.map((v,i)=>v==null||signal[i]==null?null:v-signal[i]);return{line,signal,hist};}
  function bollinger(values,period=20,mult=2){
    const mid=sma(values,period),upper=Array(values.length).fill(null),lower=Array(values.length).fill(null);
    for(let i=period-1;i<values.length;i++){const slice=values.slice(i-period+1,i+1),mean=mid[i],variance=slice.reduce((a,v)=>a+(v-mean)**2,0)/period,sd=Math.sqrt(variance);upper[i]=mean+mult*sd;lower[i]=mean-mult*sd;}
    return{mid,upper,lower};
  }
  function rollingVwap(bars,period=20){
    const out=Array(bars.length).fill(null);for(let i=period-1;i<bars.length;i++){let n=0,d=0;for(let j=i-period+1;j<=i;j++){const b=bars[j],typ=(b.high+b.low+b.close)/3;n+=typ*b.volume;d+=b.volume;}if(d)out[i]=n/d;}return out;
  }
  function stochastic(bars,period=14,smooth=3){
    const k=Array(bars.length).fill(null);for(let i=period-1;i<bars.length;i++){const s=bars.slice(i-period+1,i+1),hi=Math.max(...s.map(x=>x.high)),lo=Math.min(...s.map(x=>x.low));k[i]=hi===lo?50:100*(bars[i].close-lo)/(hi-lo);}return{k,d:sma(k.map(x=>x??0),smooth).map((v,i)=>i<period+smooth-2?null:v)};
  }
  function kst(values){
    const p=[10,13,15,20],smooth=[10,13,15,20],weights=[1,2,3,4];
    const comp=p.map((period,i)=>{const roc=values.map((v,j)=>j<period?null:(v/values[j-period]-1)*100);return sma(roc.map(x=>x??0),smooth[i]).map((v,j)=>j<period+smooth[i]-1?null:v);});
    const line=values.map((_,i)=>comp.every(a=>a[i]!=null)?comp.reduce((sum,a,j)=>sum+a[i]*weights[j],0):null);
    return{line,signal:sma(line.map(x=>x??0),9).map((v,i)=>line.slice(Math.max(0,i-8),i+1).every(x=>x!=null)&&i>=8?v:null)};
  }
  function mfi(bars,period=14){
    const out=Array(bars.length).fill(null),pos=Array(bars.length).fill(0),neg=Array(bars.length).fill(0),tp=b=>(b.high+b.low+b.close)/3;
    for(let i=1;i<bars.length;i++){const a=tp(bars[i]),b=tp(bars[i-1]),flow=a*bars[i].volume;if(a>b)pos[i]=flow;else if(a<b)neg[i]=flow;}
    for(let i=period;i<bars.length;i++){const p=pos.slice(i-period+1,i+1).reduce((a,b)=>a+b,0),n=neg.slice(i-period+1,i+1).reduce((a,b)=>a+b,0);out[i]=n===0?100:100-100/(1+p/n);}return out;
  }
  function calc(bars){
    const close=bars.map(x=>x.close),volume=bars.map(x=>x.volume),dm=atrAndDmi(bars),m=macd(close),st=stochastic(bars),obv=Array(bars.length).fill(0);
    for(let i=1;i<bars.length;i++)obv[i]=obv[i-1]+(close[i]>close[i-1]?volume[i]:close[i]<close[i-1]?-volume[i]:0);
    return{ema20:ema(close,20),ema50:ema(close,50),ema200:ema(close,200),bb:bollinger(close),vwap20:rollingVwap(bars),rsi:rsi(close),macd:m,adx:dm.adx,plusDi:dm.plus,minusDi:dm.minus,atr:dm.atr,stochastic:st,obv,mfi:mfi(bars),kst:kst(close),volumeSma:sma(volume,20)};
  }
  function lineData(bars,values){return bars.map((b,i)=>values[i]==null||!Number.isFinite(values[i])?null:{time:b.time,value:values[i]}).filter(Boolean);}
  function clearSeries(chart,list){list.forEach(s=>{try{chart.removeSeries(s);}catch(_){}});list.length=0;}
  function addLine(chart,target,bars,values,color,title,width=1){const s=chart.addSeries(LW.LineSeries,{color,lineWidth:width,title,priceLineVisible:false,lastValueVisible:false,crosshairMarkerVisible:true});s.setData(lineData(bars,values));target.push(s);return s;}
  function paintOverlays(bars,v){
    clearSeries(state.priceChart,state.overlaySeries);
    if($("ovEma20").checked)addLine(state.priceChart,state.overlaySeries,bars,v.ema20,"#f5bd4f","EMA 20",1);
    if($("ovEma50").checked)addLine(state.priceChart,state.overlaySeries,bars,v.ema50,"#49a7e8","EMA 50",1);
    if($("ovEma200").checked)addLine(state.priceChart,state.overlaySeries,bars,v.ema200,"#bd86eb","EMA 200",2);
    if($("ovBollinger").checked){addLine(state.priceChart,state.overlaySeries,bars,v.bb.upper,"#71839a","BB Upper",1);addLine(state.priceChart,state.overlaySeries,bars,v.bb.mid,"#71839a","BB Mid",1);addLine(state.priceChart,state.overlaySeries,bars,v.bb.lower,"#71839a","BB Lower",1);}
    if($("ovVwap").checked)addLine(state.priceChart,state.overlaySeries,bars,v.vwap20,"#e49a72","Rolling VWAP 20",1);
  }
  function paintVolume(bars,v){
    state.volumeSeries.setData(bars.map(b=>({time:b.time,value:b.volume,color:b.close>=b.open?"rgba(38,166,154,.62)":"rgba(239,83,80,.62)"})));
    clearSeries(state.volumeChart,state.volumeChart._smaSeries);
    addLine(state.volumeChart,state.volumeChart._smaSeries,bars,v.volumeSma,"#e9bb58","Volume SMA 20",1);
  }
  function paintIndicator(bars,v){
    clearSeries(state.indicatorChart,state.indicatorSeries);
    const key=state.indicator;
    $("indicatorTitle").textContent=key==="ADX"?"Directional Movement · ADX / +DI / −DI":key+" indicator";
    if(key==="RSI"){addLine(state.indicatorChart,state.indicatorSeries,bars,v.rsi,"#c08cf2","RSI 14",2);addLine(state.indicatorChart,state.indicatorSeries,bars,bars.map(()=>70),"#617187","70");addLine(state.indicatorChart,state.indicatorSeries,bars,bars.map(()=>30),"#617187","30");}
    else if(key==="MACD"){const s=state.indicatorChart.addSeries(LW.HistogramSeries,{priceLineVisible:false,lastValueVisible:false,base:0});s.setData(bars.map((b,i)=>({time:b.time,value:v.macd.hist[i]??0,color:(v.macd.hist[i]??0)>=0?"rgba(38,166,154,.75)":"rgba(239,83,80,.75)"})).filter((x,i)=>v.macd.hist[i]!=null));state.indicatorSeries.push(s);addLine(state.indicatorChart,state.indicatorSeries,bars,v.macd.line,"#4ea4e8","MACD",2);addLine(state.indicatorChart,state.indicatorSeries,bars,v.macd.signal,"#e7b956","Signal",1);}
    else if(key==="ADX"){addLine(state.indicatorChart,state.indicatorSeries,bars,v.adx,"#e5b64b","ADX 14",2);addLine(state.indicatorChart,state.indicatorSeries,bars,v.plusDi,"#35b69e","+DI",1);addLine(state.indicatorChart,state.indicatorSeries,bars,v.minusDi,"#ef7777","−DI",1);addLine(state.indicatorChart,state.indicatorSeries,bars,bars.map(()=>25),"#617187","25");}
    else if(key==="Stochastic"){addLine(state.indicatorChart,state.indicatorSeries,bars,v.stochastic.k,"#4ea4e8","%K",2);addLine(state.indicatorChart,state.indicatorSeries,bars,v.stochastic.d,"#e7b956","%D",1);addLine(state.indicatorChart,state.indicatorSeries,bars,bars.map(()=>80),"#617187","80");addLine(state.indicatorChart,state.indicatorSeries,bars,bars.map(()=>20),"#617187","20");}
    else if(key==="ATR")addLine(state.indicatorChart,state.indicatorSeries,bars,v.atr,"#e7b956","ATR 14",2);
    else if(key==="OBV")addLine(state.indicatorChart,state.indicatorSeries,bars,v.obv,"#4ea4e8","OBV",2);
    else if(key==="MFI"){addLine(state.indicatorChart,state.indicatorSeries,bars,v.mfi,"#4ea4e8","MFI 14",2);addLine(state.indicatorChart,state.indicatorSeries,bars,bars.map(()=>80),"#617187","80");addLine(state.indicatorChart,state.indicatorSeries,bars,bars.map(()=>20),"#617187","20");}
    else if(key==="KST"){addLine(state.indicatorChart,state.indicatorSeries,bars,v.kst.line,"#4ea4e8","KST",2);addLine(state.indicatorChart,state.indicatorSeries,bars,v.kst.signal,"#e7b956","Signal",1);}
  }
  function getVisibleBars(){return filterRange(bucketBars(state.rawBars,state.timeframe));}
  function render(){
    if(!state.rawBars.length)return;initCharts();const bars=getVisibleBars();
    if(!bars.length){$("chartStatus").textContent="No bars are available for this view.";return;}
    const v=calc(bars);
    state.candle.setData(bars.map(b=>({time:b.time,open:b.open,high:b.high,low:b.low,close:b.close})));
    paintOverlays(bars,v);paintVolume(bars,v);paintIndicator(bars,v);
    [state.priceChart,state.volumeChart,state.indicatorChart].forEach(c=>c.timeScale().fitContent());
    $("chartStatus").textContent=bars.length+" candles · "+bars[bars.length-1].time+" · Yahoo Finance";
    $("chartDate").textContent="Latest bar "+bars[bars.length-1].time;showLastOhlc();
    document.querySelectorAll("[data-timeframe]").forEach(b=>b.classList.toggle("active",b.dataset.timeframe===state.timeframe));
    document.querySelectorAll("[data-range]").forEach(b=>b.classList.toggle("active",b.dataset.range===state.range));
  }
  async function load(symbol){
    const panel=$("chartPanel");panel.hidden=false;$("chartSymbol").textContent=symbol;
    $("chartStatus").textContent="Loading chart history…";$("chartOhlc").textContent="";state.symbol=symbol;
    try{
      let payload=state.cache.get(symbol);
      if(!payload){const url="chart_data/"+encodeURIComponent(symbol)+".json";const response=await fetch(url,{cache:"no-store"});if(!response.ok)throw new Error("Chart history is not published yet ("+response.status+").");payload=await response.json();state.cache.set(symbol,payload);}
      if(state.symbol!==symbol)return;
      state.rawBars=(payload.bars||[]).map(r=>({time:r[0],open:Number(r[1]),high:Number(r[2]),low:Number(r[3]),close:Number(r[4]),volume:Number(r[5])}));
      if(!state.rawBars.length)throw new Error("No chart bars were returned for this symbol.");
      render();panel.scrollIntoView({behavior:"smooth",block:"start"});
    }catch(err){$("chartStatus").textContent=err.message||"Unable to load chart data.";}
  }
  document.addEventListener("click",event=>{
    const tf=event.target.closest("[data-timeframe]");if(tf){state.timeframe=tf.dataset.timeframe;render();}
    const range=event.target.closest("[data-range]");if(range){state.range=range.dataset.range;render();}
  });
  ["ovEma20","ovEma50","ovEma200","ovBollinger","ovVwap"].forEach(id=>document.addEventListener("change",event=>{if(event.target.id===id)render();}));
  document.addEventListener("change",event=>{if(event.target.id==="indicatorSelect"){state.indicator=event.target.value;render();}});
  window.StockChartPanel={load,refresh:render};
})();