(function(){
  var art=document.querySelector('.article');
  function all(s){return Array.prototype.slice.call(document.querySelectorAll(s));}
  var store={
    get:function(k){try{return localStorage.getItem(k);}catch(e){return null;}},
    set:function(k,v){try{localStorage.setItem(k,v);}catch(e){}}
  };

  /* 字号：存储值不可信（旧版本、手工改过、同源其他页面写入），
     <head> 里的预置脚本只认 0.8–1.6，这里必须同样兜底——
     否则 fs=9 会把 .article 的 zoom 设成 900%，正文横向溢出、整页不可读 */
  var fs=parseFloat(store.get('fs')||'1');
  if(!(fs>=0.8&&fs<=1.6))fs=1;
  function applyFs(){ if(art)art.style.zoom=fs; document.documentElement.style.setProperty('--fs',fs); var p=document.getElementById('fsPct'); if(p)p.textContent=Math.round(fs*100)+'%'; }
  var bm=document.getElementById('fsMinus'), bp=document.getElementById('fsPlus');
  if(bm)bm.addEventListener('click',function(){fs=Math.max(0.8,Math.round((fs-0.1)*10)/10);store.set('fs',fs);applyFs();});
  if(bp)bp.addEventListener('click',function(){fs=Math.min(1.6,Math.round((fs+0.1)*10)/10);store.set('fs',fs);applyFs();});

  /* 主题背景：非法值（如 "blue"）会让四套主题规则全部落空，
     四个色块也跟着全部 aria-pressed=false，用户看到「一个都没选中」 */
  var THEMES=['light','dark','paper','green'];
  var theme=store.get('theme')||'light';
  if(THEMES.indexOf(theme)<0)theme='light';
  /* 主题切换要同步 theme-color：否则站内选米黄/护眼绿后，移动端地址栏还停在浅色，
     顶部会出现一条与页面对不上的色带。色表由页面引导脚本注入（window.THEME_COLORS），
     与 CSS 的 body[data-theme=X]{background} 一一对应。 */
  function applyTheme(){ document.body.setAttribute('data-theme',theme);
    var mt=document.getElementsByName('theme-color')[0], tmap=window.THEME_COLORS;
    if(mt&&tmap&&tmap[theme])mt.setAttribute('content',tmap[theme]);
    all('.swatch').forEach(function(s){var on=s.getAttribute('data-theme')===theme;
      s.classList.toggle('on',on);s.setAttribute('aria-pressed',on?'true':'false');}); }
  all('.swatch').forEach(function(s){s.addEventListener('click',function(){theme=s.getAttribute('data-theme');store.set('theme',theme);applyTheme();});});

  /* 字体 */
  var fam=store.get('family')==='serif'?'serif':'sans';
  function applyFam(){ document.documentElement.style.setProperty('--fam',(fam==='serif')?'"Songti SC","SimSun",serif':'inherit');
    all('.fam button').forEach(function(b){var on=b.getAttribute('data-fam')===fam;
      b.classList.toggle('on',on);b.setAttribute('aria-pressed',on?'true':'false');}); }
  all('.fam button').forEach(function(b){b.addEventListener('click',function(){fam=b.getAttribute('data-fam');store.set('family',fam);applyFam();});});

  /* 设置面板开关 */
  var panel=document.getElementById('rpanel'), btnSet=document.getElementById('btnSet');
  if(btnSet)btnSet.addEventListener('click',function(e){e.stopPropagation();
    var on=panel.classList.toggle('show');btnSet.setAttribute('aria-expanded',on?'true':'false');});
  document.addEventListener('click',function(e){ if(panel&&panel.classList.contains('show')&&!panel.contains(e.target)&&e.target!==btnSet&&!btnSet.contains(e.target)){panel.classList.remove('show');btnSet.setAttribute('aria-expanded','false');} });

  applyFs();applyTheme();applyFam();

  /* 文章目录 */
  var toc=document.getElementById('toc'), tg=document.getElementById('tocToggle');
  var tocMask=document.getElementById('tocMask'), tocLastFocus=null;
  /* 复用同一个 MediaQueryList：resize 回调里重新查询可能仍返回旧值，导致断点切换后 aria 卡在另一侧 */
  var mqMobile=window.matchMedia?window.matchMedia('(max-width:980px)'):null;
  function isMobile(){return !!(mqMobile&&mqMobile.matches);}
  /* 可聚焦判定：body/documentElement 调用 focus() 是空操作（Safari 点按钮、程序化触发时 activeElement 就是 body），
     必须当作不可用，否则关闭浮层后焦点会滞留在已移出屏幕的面板里 */
  function canFocus(el){return !!(el&&el!==document.body&&el!==document.documentElement&&typeof el.focus==='function'&&document.contains(el));}
  /* aria-expanded 跟随真实可见状态：桌面默认展开，手机默认收起 */
  function syncAria(){
    if(!tg||!toc)return;
    var open=isMobile()?toc.classList.contains('show'):!toc.classList.contains('hide');
    tg.setAttribute('aria-expanded',open?'true':'false');
    if(isMobile()){
      tg.setAttribute('aria-label',open?'收起文章目录':'展开文章目录');
      /* 收起时目录整体移出屏幕，必须同时退出无障碍树，否则屏幕阅读器仍会读到不可见条目 */
      if(open)toc.removeAttribute('aria-hidden');else toc.setAttribute('aria-hidden','true');
    }else{
      toc.removeAttribute('aria-hidden');
    }
  }
  if(tg)tg.addEventListener('click',function(){
    if(isMobile()){ toc.classList.contains('show')?closeNav():openNav(); return; }
    var hide=toc.classList.toggle('hide');
    tg.textContent=hide?'‹':'›';
    tg.setAttribute('aria-label',hide?'展开文章目录':'收起文章目录');
    syncAria();
  });
  if(toc)all('.toc a').forEach(function(a){a.addEventListener('click',function(e){e.preventDefault();var id=a.getAttribute('href').slice(1);var t=document.getElementById(id);
    var reduce=window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var navWasOpen=isMobile()&&toc.classList.contains('show');
    closeNav(true);  /* 不先归位：目的地就在正文里 */
    function go(){ if(t)try{t.scrollIntoView({behavior:reduce?'auto':'smooth',block:'start'});}catch(err){t.scrollIntoView();} }
    /* 解锁 body 之后文档才重新可滚，等一帧再定位 */
    if(navWasOpen&&window.requestAnimationFrame)window.requestAnimationFrame(function(){window.requestAnimationFrame(go);});
    else go();});});

  /* 移动端目录：右侧滑入（对齐官网手机版，本站无导航菜单，仅圆形把手开关） */
  /* 抽屉覆盖整屏，背景必须锁住：否则手指在抽屉里滑动会滚动链到正文，关掉后页面已经跑位 */
  /* 抽屉打开时背景只剩「看」，不该还能 Tab 进去：把其余顶层区块整体 inert。
     不支持的浏览器（Safari<15.5 等）靠下面的 Tab 循环兜底 */
  var inertTargets=null;
  function setBackgroundInert(on){
    if(!inertTargets){
      inertTargets=[];
      var kids=document.body.children;
      for(var i=0;i<kids.length;i++){
        var el=kids[i];
        if(!el||el===toc||el===tocMask||el===tg||el.id==='smodal')continue;
        /* 目录/把手现在包在 <aside class="tools"> 里（语义地标）：容器整体跳过，
           否则 inert 会连抽屉一起冻住——看得见却点不动。 */
        if(el.contains&&(el.contains(toc)||el.contains(tg)||el.contains(tocMask)))continue;
        if(el.tagName==='SCRIPT'||el.tagName==='STYLE'||el.tagName==='LINK')continue;
        inertTargets.push(el);
      }
    }
    for(var i=0;i<inertTargets.length;i++){
      if(on)inertTargets[i].setAttribute('inert','');
      else inertTargets[i].removeAttribute('inert');
    }
  }
  function tocFocusables(){
    var nodes=toc?toc.querySelectorAll('a[href],button:not([disabled]),input:not([disabled]),[tabindex]:not([tabindex="-1"])'):[];
    var out=[];
    for(var i=0;i<nodes.length;i++){
      var el=nodes[i];
      if(el.offsetWidth||el.offsetHeight||el.getClientRects().length)out.push(el);
    }
    return out;
  }
  document.addEventListener('keydown',function(e){
    if(e.key!=='Tab'||!toc||!isMobile()||!toc.classList.contains('show'))return;
    var f=tocFocusables(); if(!f.length)return;
    var first=f[0], last=f[f.length-1], act=document.activeElement, inside=toc.contains(act);
    if(e.shiftKey){ if(!inside||act===first||act===toc){e.preventDefault();last.focus();} }
    else{ if(!inside||act===last){e.preventDefault();first.focus();} }
  });
  var lockY=0;
  function lockScroll(){
    if(!isMobile())return;
    lockY=window.pageYOffset||document.documentElement.scrollTop||0;
    document.documentElement.style.setProperty('--toc-lock',lockY+'px');
  }
  function unlockScroll(skipRestore){
    if(!lockY)return;
    var y=lockY;lockY=0;
    document.documentElement.style.setProperty('--toc-lock','0px');
    if(skipRestore)return;
    /* body 恢复静态后文档高度重建，滚动位置要在下一帧再放回去 */
    if(window.requestAnimationFrame)window.requestAnimationFrame(function(){try{window.scrollTo(0,y);}catch(e){}});
    else try{window.scrollTo(0,y);}catch(e){}
  }
  function openNav(){
    if(!toc)return;
    tocLastFocus=document.activeElement;
    /* 先记位移再加锁：加锁后 body 变 fixed，pageYOffset 立刻归零，反过来就读不到原位置 */
    lockScroll();
    setBackgroundInert(true);
    toc.classList.remove('hide'); toc.classList.add('show');
    if(tocMask)tocMask.classList.add('show');
    document.body.classList.add('nav-open');
    syncAria();
    /* 焦点移入面板：键盘用户可直接 Tab 浏览日期，Esc 关闭 */
    if(isMobile()){ try{toc.focus();}catch(err){} }
  }
  function closeNav(skipRestore){
    if(!toc)return;
    var wasOpen=toc.classList.contains('show');
    toc.classList.remove('show');
    if(tocMask)tocMask.classList.remove('show');
    document.body.classList.remove('nav-open');
    unlockScroll(skipRestore);
    setBackgroundInert(false);
    /* 先把焦点移出面板，再同步 aria-hidden，避免「焦点元素在 aria-hidden 子树内」 */
    if(wasOpen&&isMobile()){
      var back=canFocus(tocLastFocus)?tocLastFocus:tg;
      if(back&&back.focus){try{back.focus();}catch(err){}}
    }
    syncAria();
    tocLastFocus=null;
  }
  /* 不能用 addEventListener('click',closeNav)：监听器会把 MouseEvent 传进 skipRestore，
     被当成「不归位」，于是点遮罩关闭后页面直接跳到顶部 */
  if(tocMask)tocMask.addEventListener('click',function(){closeNav();});
  syncAria();
  /* 断点切换时清掉移动端抽屉状态，并重新同步 aria（避免桌面/手机状态互相污染） */
  function onBreakpoint(){
    if(toc&&toc.classList.contains('show')&&!isMobile())closeNav();
    syncAria();
  }
  var rzTimer=null;
  window.addEventListener('resize',function(){
    /* resize 回调里媒体查询可能还没更新，延后一拍再判定 */
    if(rzTimer)clearTimeout(rzTimer);
    rzTimer=setTimeout(onBreakpoint,60);
  });
  if(mqMobile){
    if(mqMobile.addEventListener)mqMobile.addEventListener('change',onBreakpoint);
    else if(mqMobile.addListener)mqMobile.addListener(onBreakpoint);
  }
  /* 首次布局前后各同步一次：脚本可能在最终宽度确定前就执行过 */
  syncAria();
  if(window.requestAnimationFrame)window.requestAnimationFrame(syncAria);
  window.addEventListener('load',syncAria);

  /* 目录高亮 + 回到顶部：共用 passive 滚动监听，rAF 节流避免主线程抖动 */
  var dayEls=all('.day'), tocLinks=all('.toc a'), toTop=document.getElementById('toTop'), ticking=false;
  function syncToc(){
    ticking=false;
    var cur=0;
    for(var i=0;i<dayEls.length;i++){if(dayEls[i].getBoundingClientRect().top<=140)cur=i;}
    /* 页底特判：最后一天往往无法滚到 140px 以上，否则它永远不会高亮 */
    var maxY=document.documentElement.scrollHeight-window.innerHeight;
    if(maxY>2&&(window.pageYOffset||document.documentElement.scrollTop||0)>=maxY-2)cur=dayEls.length-1;
    for(var i=0;i<tocLinks.length;i++){tocLinks[i].classList.toggle('on',i===cur);}
  }
  /* 滚动隐藏 / 停住显示：对齐官网 Headroom（滑动时按钮滑出，停住 180ms 后滑回） */
  var idle=null;
  function overlayOpen(){var m=document.getElementById('smodal'),p=document.getElementById('rpanel');
    return !!((m&&m.classList.contains('show'))||(p&&p.classList.contains('show')));}
  function onScroll(init){
    if(!init&&!overlayOpen()){document.body.classList.add('scrolling');
      if(idle)clearTimeout(idle);idle=setTimeout(function(){document.body.classList.remove('scrolling');},180);}
    if(toTop)toTop.classList.toggle('show',(window.pageYOffset||document.documentElement.scrollTop||0)>500);
    if(!ticking&&dayEls.length){ticking=true;window.requestAnimationFrame(syncToc);}
  }
  window.addEventListener('scroll',function(){onScroll(false);},{passive:true});
  onScroll(true);   /* 页面加载到中段刷新时也能正确初始化（不触发隐藏） */
  if(toTop)toTop.addEventListener('click',function(){
    var reduce=window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    window.scrollTo({top:0,behavior:reduce?'auto':'smooth'});
  });

  /* 搜索 */
  var modal=document.getElementById('smodal'), input=document.getElementById('sinput'), res=document.getElementById('sres'), btnSearch=document.getElementById('btnSearch'), idx=null, loading=false, lastFocus=null, timer=null;
  function esc(s){return (s||'').replace(/[&<>]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;'}[c];});}
  function loadIdx(cb){ if(window.SEARCH_INDEX){idx=window.SEARCH_INDEX;cb&&cb();return;} if(loading)return; loading=true;
    var sc=document.createElement('script'); sc.src='../data/index.js?v='+(window.ASSET_VER||'');
    sc.onload=function(){idx=window.SEARCH_INDEX||[];
      /* 一次性预计算小写检索串，避免每次输入都重复拼接 4563+ 条字符串 */
      for(var i=0;i<idx.length;i++){var it=idx[i];it.h=((it.name||'')+' '+(it.desc||'')+' '+(it.date||'')+' '+(it.ym||'')).toLowerCase();}
      loading=false;cb&&cb();};
    sc.onerror=function(){loading=false; res.innerHTML='<div class="serr">索引加载失败，请刷新重试</div>';};
    document.body.appendChild(sc); }
  function render(){ if(!idx){ if(input&&input.value) res.innerHTML='<div class="smsg">正在加载索引…</div>'; return; }
    var q=(input.value||'').trim().toLowerCase(); res.innerHTML=''; if(!q)return; var n=0;
    for(var i=0;i<idx.length&&n<50;i++){ var it=idx[i];
      var hay=it.h||(((it.name||'')+' '+(it.desc||'')+' '+(it.date||'')+' '+(it.ym||'')).toLowerCase());
      if(hay.indexOf(q)>=0){
        if(!/^\d{4}-\d{2}$/.test(it.ym)||!/^day-\d+$/.test(it.anchor))continue;
        n++; var a=document.createElement('a'); a.href='../month/'+it.ym+'.html#'+it.anchor;
        a.innerHTML='<span class="m">'+esc(it.ym)+' · '+esc(it.date)+'</span><br>'+esc(it.name)+(it.desc?' — '+esc(it.desc.slice(0,42)):''); res.appendChild(a);} }
    if(n===0) res.innerHTML='<div class="smsg">没有找到</div>';
    else if(n>=50){var more=document.createElement('div');more.className='smore';more.textContent='已显示前 50 条，输入更准确的关键词可缩小范围';res.appendChild(more);} }
  function openS(){ if(!modal)return; lastFocus=document.activeElement; modal.classList.add('show');
    if(btnSearch)btnSearch.setAttribute('aria-expanded','true');
    /* 与抽屉同一套「真实模态」处理：aria-modal 只是给读屏的声明，必须真的把背景关掉，
       否则手指在遮罩空白处上滑会滚动链到正文、读屏游标也还能读到背后的内容 */
    setBackgroundInert(true);
    var sbw=window.innerWidth-document.documentElement.clientWidth;
    if(sbw>0)document.documentElement.style.setProperty('--sbw',sbw+'px');
    document.body.classList.add('s-open');
    document.documentElement.style.overflow='hidden';
    input.value=''; res.innerHTML=''; input.focus(); loadIdx(function(){ if(input.value) render(); }); }
  function closeS(){ if(!modal)return; modal.classList.remove('show');
    if(btnSearch)btnSearch.setAttribute('aria-expanded','false');
    /* 先解除 inert 与滚动锁，再还焦点：inert 元素上的 focus() 是空操作 */
    setBackgroundInert(false);
    document.body.classList.remove('s-open');
    document.documentElement.style.overflow='';
    document.documentElement.style.removeProperty('--sbw');
    /* 关闭后归还焦点：触发元素不可聚焦时兜底回搜索按钮，避免焦点掉到 body 顶部 */
    var back=canFocus(lastFocus)?lastFocus:btnSearch;
    if(back){try{back.focus();}catch(e){}} }
  if(btnSearch)btnSearch.addEventListener('click',openS);
  if(modal)modal.addEventListener('click',function(e){if(e.target===modal)closeS();});
  /* 点搜索结果要先把弹层关掉：命中当月的条目只是同文档 hash 跳转，不关弹层
     用户会以为「点了没反应」（页面在弹层背后滚了，他看到还是那张结果列表）；
     跨页导航时提前关闭，也避免从月页后退回来时 DOM 被 bfcache 还原成
     「弹层开着 + html overflow:hidden」，整页不能滚。
     带 Ctrl/⌘/Shift 的是「新标签页打开」，用户还留在本页，保留弹层。 */
  if(res)res.addEventListener('click',function(e){
    if(e.ctrlKey||e.metaKey||e.shiftKey||e.button>0)return;
    var a=e.target&&e.target.closest?e.target.closest('a'):null;
    if(a)closeS();
  });
  document.addEventListener('keydown',function(e){
    if(e.key==='Escape'&&modal&&modal.classList.contains('show')){closeS();return;}
    if(e.key==='Escape'&&toc&&toc.classList.contains('show')){closeNav();return;}
    if(e.key==='Tab'&&modal&&modal.classList.contains('show')){
      var links=res.querySelectorAll('a'), first=input, last=links.length?links[links.length-1]:input;
      if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus();}
      else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus();}
    }
  });
  if(input)input.addEventListener('input',function(){if(timer)clearTimeout(timer);timer=setTimeout(render,120);});
})();