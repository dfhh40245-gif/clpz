p = "frontend/clpz.html"
s = open(p, encoding="utf-8").read()

# 1) showView: templates in the title map + load hook
old = "document.title='CLPZ — '+({dashboard:'Studio',projects:'Projects',settings:'Workspace',clips:'Your clips',processing:'Creating clips'}[n]||'Studio');if(n==='dashboard')updateDashboard();if(n==='projects')loadProjects();if(n==='settings')loadDiagnostics();"
new = "document.title='CLPZ — '+({dashboard:'Studio',projects:'Projects',templates:'Caption styles',settings:'Settings',clips:'Your clips',processing:'Creating clips'}[n]||'Studio');if(n==='dashboard')updateDashboard();if(n==='projects')loadProjects();if(n==='templates')renderTemplates();if(n==='settings')loadDiagnostics();"
assert old in s, "showView title map not found"
s = s.replace(old, new)

# 2) renderTemplates: caption presets using the real preset list
old2 = "    // ── Dashboard ──"
new2 = '''    // ── Templates (caption presets) ──
    const CAP_PRESETS=[
      {id:'clean',name:'Clean',desc:'White text, soft shadow — works everywhere'},
      {id:'bold',name:'Bold',desc:'Heavy weight, punchy highlight word'},
      {id:'minimal',name:'Minimal',desc:'Small, quiet, lower third'},
      {id:'subtitle',name:'Subtitle',desc:'Classic film-style readable lines'},
      {id:'highlight',name:'Highlight',desc:'Amber key word, calm rest'},
      {id:'creator',name:'Creator',desc:'Big centered social-ready captions'},
      {id:'boxed',name:'Boxed',desc:'Backed plate for busy footage'},
    ];
    function renderTemplates(){
      const g=$('#template-grid');if(!g)return;
      let saved={};try{saved=JSON.parse(localStorage.getItem('clpz.defaultCapCfg')||'{}');}catch(_){}
      g.innerHTML=CAP_PRESETS.map(p=>`<button class="setting template-card ${saved.preset===p.id?'good':''}" data-preset="${p.id}" style="text-align:left;cursor:pointer"><small>${p.name}${saved.preset===p.id?' · default':''}</small><strong style="white-space:normal;overflow:visible;text-transform:none;font-size:12px;color:var(--muted);margin-top:6px">${p.desc}</strong></button>`).join('');
      $$('.template-card',g).forEach(b=>b.addEventListener('click',()=>{localStorage.setItem('clpz.defaultCapCfg',JSON.stringify({preset:b.dataset.preset,enabled:true}));renderTemplates();toast(`${b.querySelector('small').textContent.split(' ·')[0]} is now your default caption style.`);}));
    }

    // ── Theme toggle (light is secondary; dark is the product default) ──
    function applyTheme(t){document.documentElement.style.colorScheme=t==='light'?'light':'dark';document.body.classList.toggle('light-theme',t==='light');localStorage.setItem('clpz.appTheme',t);}
    $('#theme-toggle')?.addEventListener('click',()=>{applyTheme(document.body.classList.contains('light-theme')?'dark':'light');});
    try{if(localStorage.getItem('clpz.appTheme')==='light')applyTheme('light');}catch(_){}

    // ── Dashboard ──'''
assert old2 in s, "dashboard marker not found"
s = s.replace(old2, new2, 1)

# 3) Desktop-mode: credits now matter in desktop too — only hide the paywall
old3 = '''      const hideDesktopOnly=()=>{
        const ids=['auth-modal','paywall','stat-credits','stat-cost'];
        ids.forEach(id=>{const el=document.getElementById(id);if(el){el.style.display='none';}});
        const statCredits=document.getElementById('stat-credits');
        const statCost=document.getElementById('stat-cost');
        if(statCredits?.parentElement) statCredits.parentElement.style.display='none';
        if(statCost?.parentElement) statCost.parentElement.style.display='none';
        const area=document.getElementById('user-area');if(area) area.style.display='none';
      };
      hideDesktopOnly();'''
new3 = '''      const hideDesktopOnly=()=>{
        const el=document.getElementById('paywall');if(el) el.style.display='none';
      };
      hideDesktopOnly();'''
assert old3 in s, "hideDesktopOnly not found"
s = s.replace(old3, new3)

# 4) showPaywall in desktop mode: route to auth-free message via toast instead
old4 = "function showPaywall(){$$('.view').forEach(v=>v.classList.remove('active'));$('#paywall').classList.add('show');$('#topbar').style.display='';}"
new4 = "function showPaywall(){if(DESKTOP_MODE){toast('You are out of credits. More credits are coming soon — sign in on the website to manage your plan.');return;}$$('.view').forEach(v=>v.classList.remove('active'));$('#paywall').classList.add('show');$('#topbar').style.display='';}"
assert old4 in s, "showPaywall not found"
s = s.replace(old4, new4)

# 5) Greeting: keep the reference headline intact — user name goes to the badge only
old5 = "      if(state.user){$('#dash-greeting').textContent=`Welcome back, ${state.user.display_name||state.user.email.split('@')[0]}.`;}\n"
assert old5 in s
s = s.replace(old5, "")

open(p, "w", encoding="utf-8", newline="").write(s)
print("JS updates OK")
