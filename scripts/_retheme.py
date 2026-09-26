p = "frontend/clpz.html"
s = open(p, encoding="utf-8").read()

# 1) Base tokens -> warm reference system
old_root = '    :root { color-scheme:dark; --bg:#0a0a0b; --surface:#141416; --surface-2:#1a1a1d; --line:#232327; --text:#f2f1ee; --muted:#a2a2a8; --quiet:#6d6d74; --gold:#e9e7e2; --gold-dark:#131315; --green:#8fae97; --red:#f87171; }'
new_root = '    :root { color-scheme:dark; --bg:#050505; --surface:#121010; --surface-2:#1a1614; --line:#262019; --text:#f5efe5; --muted:#a89e91; --quiet:#6f665c; --accent:#e29742; --accent-soft:rgba(226,151,66,.14); --gold:#e29742; --gold-dark:#14100b; --green:#9db5a0; --red:#f87171; }'
assert old_root in s, "root tokens not found"
s = s.replace(old_root, new_root)

# 2) Replace the entire studio-refinement override block with the reference UI system
start = s.index('  <style id="studio-refinement">')
end = s.index('</style>', start) + len('</style>')

new_block = '''  <style id="studio-refinement">
    /* -- Reference UI system (docs/ui-checks reference) --
       near-black bg, warm ambient glow, cream text, amber accent,
       floating icon rail, phone-centered hero. */
    :root{--rail-bg:rgba(16,13,10,.72);--rail-line:rgba(255,255,255,.08)}
    ::selection{background:var(--accent);color:#14100b}
    :focus-visible{outline:2px solid var(--accent);outline-offset:3px}
    button,a,input{touch-action:manipulation} button{min-height:40px}
    html,body{background:var(--bg)}
    body{background:
      radial-gradient(900px 520px at 50% 34%, rgba(146,84,26,.20), rgba(74,44,14,.10) 42%, rgba(5,5,5,0) 72%),
      radial-gradient(1400px 900px at 50% 55%, rgba(56,34,14,.28), rgba(5,5,5,0) 70%),
      var(--bg);
      background-attachment:fixed}

    /* Topbar: transparent overlay brand + round controls */
    .topbar{position:fixed;top:0;left:0;right:0;z-index:30;height:84px;padding:0 44px;display:flex;align-items:center;justify-content:space-between;border:0;background:transparent;backdrop-filter:none;pointer-events:none}
    .topbar>*{pointer-events:auto}
    .brand{font-size:27px;font-weight:800;letter-spacing:.02em;color:#f5efe5}
    .brand-mark{display:none}
    .nav{display:none}
    .nav-right{display:flex;align-items:center;gap:14px}
    .round-btn{display:grid;place-items:center;width:44px;height:44px;border:1px solid var(--rail-line);border-radius:50%;background:var(--rail-bg);color:var(--muted);font-size:17px;transition:background .18s,color .18s,border .18s}
    .round-btn:hover{color:var(--text);border-color:rgba(255,255,255,.16)}
    #cloud-toggle{display:none}
    .user-badge{border:1px solid var(--rail-line);border-radius:999px;background:var(--rail-bg);padding:9px 14px}
    .user-badge .credits{color:var(--accent)}

    /* Floating rail */
    .rail{position:fixed;z-index:30;left:34px;top:50%;transform:translateY(-50%);display:flex;flex-direction:column;gap:8px;padding:12px 10px;border:1px solid var(--rail-line);border-radius:999px;background:var(--rail-bg)}
    .rail button{position:relative;display:grid;place-items:center;width:46px;height:46px;border:0;border-radius:50%;background:transparent;color:var(--muted);font-size:19px;transition:background .18s,color .18s}
    .rail button:hover{color:var(--text);background:rgba(255,255,255,.06)}
    .rail button.active{color:var(--accent);background:radial-gradient(closest-side, rgba(226,151,66,.22), rgba(226,151,66,.08))}
    .rail button::after{content:attr(data-tip);position:absolute;left:calc(100% + 14px);top:50%;transform:translateY(-50%);white-space:nowrap;border:1px solid var(--rail-line);border-radius:8px;background:#171310;color:var(--text);font-size:11px;padding:5px 10px;opacity:0;pointer-events:none;transition:opacity .15s}
    .rail button:hover::after{opacity:1}
    .shell{padding-left:0}
    main{padding-left:110px;padding-right:44px}

    /* Buttons: clean, warm accent for primary */
    .primary{color:#14100b;background:var(--accent);border-radius:999px}
    .primary:hover{background:#efa74d}
    .secondary{border:1px solid var(--line);color:var(--text);background:rgba(255,255,255,.03)}
    .secondary:hover{background:rgba(255,255,255,.07)}
    .quiet-btn:hover{color:#fff;background:rgba(255,255,255,.06)}

    /* -- HOME = the reference composition -- */
    .container{width:min(1240px,100%);padding:0 38px 60px}
    .hero{min-height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;position:relative;padding-top:40px}
    .hero-eyebrow{display:inline-flex;align-items:center;gap:12px;color:var(--accent);font:650 11px 'Inter',system-ui,sans-serif;letter-spacing:.34em;text-transform:uppercase}
    .hero-eyebrow::before{content:"";width:34px;height:1px;background:var(--accent);opacity:.8}
    .hero-title{margin:18px 0 0;font-size:clamp(44px,6vw,74px);font-weight:600;letter-spacing:-.03em;line-height:1.06;color:#f5efe5}
    .hero-title em{font-style:normal;color:var(--accent)}
    .hero-sub{margin:14px 0 0;color:var(--muted);font-size:16px}
    .hero-stage{position:relative;margin-top:34px;display:flex;align-items:center;justify-content:center;gap:clamp(28px,6vw,96px)}
    .hero-side-label{display:flex;align-items:center;gap:12px;color:var(--accent);font:650 10px 'Inter',system-ui,sans-serif;letter-spacing:.3em;text-transform:uppercase;text-align:left;line-height:1.9}
    .hero-side-label::before{content:"";width:22px;height:1px;background:var(--accent);flex:0 0 auto}
    .hero-steps{display:flex;flex-direction:column;gap:18px;font:600 11px 'Inter',system-ui,sans-serif;letter-spacing:.28em;text-transform:uppercase;color:#8d8478;text-align:left}
    .hero-steps span:first-child{color:#c9bfae}
    .phone{position:relative;width:250px;aspect-ratio:9/19;border-radius:38px;border:1px solid #2c2620;background:#0b0a09;box-shadow:0 40px 90px rgba(0,0,0,.65), inset 0 0 0 6px #16120e;overflow:hidden}
    .phone .phone-notch{position:absolute;z-index:3;top:12px;left:50%;transform:translateX(-50%);width:78px;height:20px;border-radius:12px;background:#050505}
    .phone video,.phone .phone-empty{position:absolute;inset:8px;width:calc(100% - 16px);height:calc(100% - 16px);object-fit:cover;border-radius:30px;background:
      radial-gradient(140px 180px at 50% 38%, rgba(120,70,25,.30), rgba(10,8,6,0) 70%), #0a0908}
    .phone-empty{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;color:#8d8478}
    .phone-caption{position:absolute;z-index:2;left:0;right:0;bottom:20%;text-align:center;font:800 15px 'Inter',system-ui,sans-serif;letter-spacing:.02em;text-transform:uppercase;color:#fff;text-shadow:0 2px 10px rgba(0,0,0,.8)}
    .phone-caption b{color:var(--accent)}
    .phone-bar{position:absolute;z-index:2;left:22px;right:22px;bottom:14px}
    .phone-bar .track{height:3px;border-radius:99px;background:rgba(255,255,255,.18)}
    .phone-bar .track i{display:block;width:28%;height:100%;border-radius:inherit;background:var(--accent)}
    .phone-meta{display:flex;justify-content:space-between;margin-top:7px;color:#b6ac9d;font:600 10px ui-monospace,Consolas,monospace;letter-spacing:.06em}
    .hero-import{position:absolute;left:50%;bottom:96px;transform:translateX(-50%);display:flex;flex-direction:column;align-items:center;gap:12px;z-index:5;width:min(560px,92%)}
    .hero-url{display:flex;align-items:center;gap:8px;width:100%;padding:6px 6px 6px 16px;border:1px solid var(--rail-line);border-radius:999px;background:rgba(12,10,8,.85)}
    .hero-url input{flex:1;min-width:0;border:0;outline:0;background:transparent;color:var(--text);font-size:13px;padding:9px 0}
    .hero-url input::placeholder{color:#7c7368}
    .hero-or{display:flex;align-items:center;gap:10px;color:var(--quiet);font:600 9px ui-monospace,monospace;letter-spacing:.24em;text-transform:uppercase}
    .hero-or::before,.hero-or::after{content:"";height:1px;width:46px;background:var(--line)}
    .hero-actions{display:flex;gap:10px;align-items:center}
    .hero-footer{position:absolute;left:0;right:0;bottom:26px;display:flex;flex-direction:column;align-items:center;gap:10px;color:#7c7368;font:600 10px 'Inter',system-ui,sans-serif;letter-spacing:.34em;text-transform:uppercase}
    .hero-footer::before{content:"";width:1px;height:26px;background:var(--accent);opacity:.8}

    /* Stats: quiet inline strip under hero (visible on scroll) */
    .stat-row{margin-top:56px;grid-template-columns:repeat(4,1fr)}
    .stat{border:1px solid var(--line);border-radius:14px;background:rgba(18,16,16,.7);padding:16px 20px}
    .stat.gold strong,.stat strong{color:var(--text)}
    .stat.gold small{color:var(--accent)}

    .studio-eyebrow{display:none}
    .dash-hero{display:none}

    /* Quick forge: hidden on home (import lives in the hero); kept for compat */
    .quick-forge{display:none}
    .hero-import .error{position:absolute;top:100%;margin-top:8px}

    /* Sections below the hero keep the calm look */
    .section-head h2{font-size:22px;letter-spacing:-.4px}
    .project-visual{background:linear-gradient(145deg,#221a12,#141010)}
    .project-visual span{color:var(--accent)}
    .clip-actions .edit{background:var(--accent);color:#14100b}
    .tool-btn.active{border-color:rgba(226,151,66,.5);background:rgba(226,151,66,.12);color:#f0c58a}
    input[type=range]::-webkit-slider-thumb{background:var(--accent)}
    .bar i{background:var(--accent)}
    .stage.active .stage-mark{border-color:rgba(226,151,66,.5);color:var(--accent);background:var(--accent-soft)}
    .timer-value{color:var(--accent)}
    .link-box:focus-within,.hero-url:focus-within{border-color:rgba(226,151,66,.55)}
    .modal-actions a{color:#14100b;background:var(--accent)}
    .eyebrow.gold,.pill.gold{color:#f0c58a;border-color:rgba(226,151,66,.3);background:rgba(226,151,66,.08)}
    .stage .stage-detail{color:var(--accent)}
    .caption-sample{background:rgba(255,255,255,.04)}

    .empty{background:rgba(18,16,16,.6)}

    /* processing/settings/projects get vertical rhythm under the rail */
    .processing{padding-top:120px}
    #view-projects,#view-settings,#view-clips{padding-top:110px}

    @media(max-width:900px){
      .rail{left:12px;padding:8px 6px}
      .rail button{width:40px;height:40px;font-size:17px}
      main{padding-left:70px;padding-right:16px}
      .topbar{padding:0 18px}
      .hero-stage{gap:18px}
      .hero-side-label{display:none}
      .hero-steps{display:none}
      .hero-import{bottom:70px}
    }
  </style>'''

s = s[:start] + new_block + s[end:]
open(p, "w", encoding="utf-8", newline="").write(s)
print("CSS replaced OK")
