(()=>{'use strict';
if(document.documentElement.dataset.appShellReady)return;
const headings=[...document.querySelectorAll('h1,h2,h3')].filter(h=>!h.closest('.app-shell-nav,.app-shell-mobile,.modal-bg,[role=dialog],.modal')&&(h.textContent||'').trim().length>1);
const seen=new Set(),items=[];
for(const h of headings){const label=(h.textContent||'').replace(/\s+/g,' ').trim(),key=label.toLowerCase();if(seen.has(key))continue;seen.add(key);if(!h.id)h.id='workspace-section-'+items.length;items.push({id:h.id,label});}
for(const [selector,label] of [['.top','Overview'],['.toolbar','Filters'],['.filters','Filters'],['.chart-panel','Charts'],['.chart-section','Charts'],['.tablewrap','Stocks']]){
 const el=document.querySelector(selector);if(!el||items.some(x=>x.id===el.id))continue;
 if(!el.id)el.id='workspace-'+label.toLowerCase()+'-'+items.length;
 items.push({id:el.id,label});
}
if(!items.length)return;
document.documentElement.dataset.appShellReady='1';
const classify=s=>{s=s.toLowerCase();if(/overview|dashboard|summary|market snapshot|at a glance/.test(s))return'Overview';if(/shortlist|priority|action centre|action center|top candidates|ranked candidates|ranked stocks|all stocks|universe|stock list|movers|new entrants|score upgrades|forensic alerts|watchlist|high-conviction|hot picks/.test(s))return'Stocks';if(/filter|screen criteria|search stocks|screen setup/.test(s))return'Filters';if(/chart|sector|performance|distribution|market breadth/.test(s))return'Charts';if(/change tracking|recent changes|daily changes|market snapshot/.test(s))return'Overview';return'More'};
const preferred=[['Overview',['.top','#view-dashboard']],['Stocks',['.section h2','#view-dashboard h2']],['Filters',['.toolbar','.filters','#view-screener']],['Charts',['.chart-panel','.chart-section']]],quick=preferred.map(([group,selectors])=>{for(const selector of selectors){const target=document.querySelector(selector);if(target){const item=items.find(x=>x.id===target.id);if(item)return item;if(!target.id){target.id='workspace-'+group.toLowerCase()+'-'+items.length;const item={id:target.id,label:group};items.push(item);return item;}}}return items.find(x=>x.label===group)||items.find(x=>classify(x.label)===group);}).filter(Boolean).filter((item,index,all)=>all.findIndex(x=>x.id===item.id)===index),used=new Set(quick.map(x=>x.id));
const nav=document.createElement('aside');nav.className='app-shell-nav';nav.setAttribute('aria-label','Workspace sections');
nav.innerHTML='<div class="app-shell-brand">India Equity Research</div><div class="app-shell-navlist"></div><a class="app-shell-back" href="../">← Screener selection</a>';
const side=nav.querySelector('.app-shell-navlist');
function link(item){const a=document.createElement('a');a.href='#'+item.id;a.textContent=item.label;a.title=item.label;a.addEventListener('click',event=>{const target=document.getElementById(item.id);if(!target)return;const hiddenView=target.closest('section[id^="view-"].hidden')||(target.matches('section[id^="view-"].hidden')?target:null);if(target.classList.contains('hidden')||hiddenView){const view=hiddenView?hiddenView.id.slice(5):(item.id.startsWith('view-')?item.id.slice(5):'');const nativeTab=view?[...document.querySelectorAll('.nav-btn')].find(button=>button.getAttribute('data-view')===view):null;if(nativeTab){event.preventDefault();nativeTab.click();requestAnimationFrame(()=>{const visibleTarget=document.getElementById(item.id)||document.getElementById('view-'+view);const searchInput=visibleTarget?.querySelector('#searchInput');const focusTarget=searchInput||visibleTarget;if(searchInput)searchInput.focus({preventScroll:true});if(focusTarget)focusTarget.scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'start'});});return;}}target.scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'start'});});return a;}
for(const item of items)side.append(link(item));
const mobile=document.createElement('nav');mobile.className='app-shell-mobile';mobile.setAttribute('aria-label','Quick section navigation');
for(const item of quick)mobile.append(link(item));
const remaining=items.filter(x=>!used.has(x.id));
if(remaining.length){const more=document.createElement('details');more.className='app-shell-more';const summary=document.createElement('summary');summary.textContent='More';more.append(summary);const panel=document.createElement('div');panel.className='app-shell-more-panel';for(const item of remaining){const a=link(item);a.addEventListener('click',()=>more.open=false);panel.append(a);}const home=document.createElement('a');home.href='../';home.textContent='← Screener selection';home.className='app-shell-mobile-home';panel.append(home);more.append(panel);mobile.append(more);}else{const more=document.createElement('details');more.className='app-shell-more';const summary=document.createElement('summary');summary.textContent='More';more.append(summary);const panel=document.createElement('div');panel.className='app-shell-more-panel';const home=document.createElement('a');home.href='../';home.textContent='← Screener selection';home.className='app-shell-mobile-home';panel.append(home);more.append(panel);mobile.append(more);}
const content=document.querySelector('.wrap')||document.querySelector('main')||document.body;content.classList.add('app-shell-content');
if(content!==document.body){
 if(!content.id)content.id='app-shell-main-content';
 if(!content.hasAttribute('tabindex'))content.setAttribute('tabindex','-1');
 const skip=document.createElement('a');skip.className='app-shell-skip';skip.href='#'+content.id;skip.textContent='Skip to main content';
 skip.addEventListener('click',event=>{event.preventDefault();content.focus({preventScroll:true});content.scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'start'});});
 document.body.prepend(skip);
}
document.body.append(nav,mobile);
const moreMenu=mobile.querySelector('.app-shell-more');
if(moreMenu){
 const summary=moreMenu.querySelector('summary');
 document.addEventListener('keydown',event=>{
  if(event.key==='Escape'&&moreMenu.open){moreMenu.open=false;summary.focus();}
 });
 document.addEventListener('click',event=>{
  if(moreMenu.open&&!moreMenu.contains(event.target))moreMenu.open=false;
 });
}
const links=[...nav.querySelectorAll('a[href^="#"]'),...mobile.querySelectorAll('a[href^="#"]')];
if('IntersectionObserver'in window){const observer=new IntersectionObserver(entries=>{for(const entry of entries)if(entry.isIntersecting)for(const a of links){if(a.hash==='#'+entry.target.id)a.setAttribute('aria-current','location');else a.removeAttribute('aria-current');}},{rootMargin:'-15% 0px -72% 0px'});for(const item of items){const el=document.getElementById(item.id);if(el)observer.observe(el);}}
})();