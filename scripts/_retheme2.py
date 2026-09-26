p = "frontend/clpz.html"
s = open(p, encoding="utf-8").read()

# ── 1) Topbar: brand + theme + profile (round, top-right) ──
old_topbar = '''    <header class="topbar" id="topbar">
      <a class="brand" href="#dashboard" data-nav="dashboard"><span class="brand-mark">✂</span><span>CLPZ</span></a>
      <nav class="nav" aria-label="Primary">
        <button data-nav="dashboard" class="active">Dashboard</button>
        <button data-nav="projects">Projects</button>
        <button data-nav="settings">Settings</button>
      </nav>
      <div class="nav-right">
        <button type="button" class="quiet-btn" id="cloud-toggle">Cloud account</button>
        <div id="user-area"></div>
      </div>
    </header>'''
new_topbar = '''    <header class="topbar" id="topbar">
      <a class="brand" href="#dashboard" data-nav="dashboard"><span>CLPZ</span></a>
      <div class="nav-right">
        <button type="button" class="round-btn" id="theme-toggle" title="Toggle theme" aria-label="Toggle theme">☾</button>
        <button type="button" class="quiet-btn" id="cloud-toggle">Cloud account</button>
        <div id="user-area"></div>
      </div>
    </header>
    <nav class="rail" aria-label="Primary">
      <button data-nav="dashboard" class="active" data-tip="Home" aria-label="Home">⌂</button>
      <button data-nav="projects" data-tip="Projects" aria-label="Projects">▣</button>
      <button data-nav="templates" data-tip="Caption styles" aria-label="Caption styles">▦</button>
      <button data-nav="settings" data-tip="Settings" aria-label="Settings">⚙</button>
    </nav>'''
assert old_topbar in s, "topbar not found"
s = s.replace(old_topbar, new_topbar)

# ── 2) Dashboard view -> reference hero ──
start = s.index('      <section class="view active" id="view-dashboard">')
end = s.index('      <!-- ── Processing')
new_dash = '''      <section class="view active" id="view-dashboard">
        <div class="hero">
          <span class="hero-eyebrow">Desktop Video Studio</span>
          <h1 class="hero-title">Find the clip<br>inside the <em>video.</em></h1>
          <p class="hero-sub">Transcribed. Cut. Reframed. Captioned. On your device.</p>

          <div class="hero-stage">
            <div class="hero-side-label">From long form<br>to short form</div>
            <div class="phone" id="hero-phone">
              <div class="phone-notch"></div>
              <div class="phone-empty" id="phone-empty">
                <span style="font-size:22px">✂</span>
                <span style="font:600 10px 'Inter',sans-serif;letter-spacing:.22em;text-transform:uppercase">Your clip appears here</span>
              </div>
              <div class="phone-caption">This <b>changed</b> everything</div>
              <div class="phone-bar"><div class="track"><i></i></div>
                <div class="phone-meta"><span>00:12 / 00:45</span><span>⛶</span></div>
              </div>
            </div>
            <div class="hero-steps">
              <span>Transcribe</span><span>Find moments</span><span>Cut &amp; reframe</span><span>Add captions</span><span>Export</span>
            </div>
          </div>

          <div class="hero-import">
            <div class="hero-url"><input id="url" type="url" inputmode="url" placeholder="Paste a YouTube link..." aria-label="YouTube URL"><button id="forge-url" class="primary">Create clips</button></div>
            <div class="hero-or">or</div>
            <div class="hero-actions">
              <input id="file" type="file" accept="video/mp4,video/quicktime,video/x-matroska,video/webm,video/x-msvideo,video/*" hidden>
              <button class="secondary" id="upload-box" type="button">↑ Import a video file</button>
              <span class="allowed" style="margin:0">MP4 · MOV · MKV · WebM · AVI</span>
            </div>
            <div class="selected-file" id="selected-file"><span class="file-badge">▣</span><div class="file-details"><strong id="file-name"></strong><span id="file-size"></span></div><button class="quiet-btn" id="change-file" type="button">Change</button><button class="quiet-btn" id="remove-file" type="button" aria-label="Remove selected video">×</button><button class="primary" id="forge-file" type="button">Create clips</button></div>
            <div class="error" role="alert" id="error"></div>
          </div>

          <div class="hero-footer">Built for creators</div>
        </div>

        <div class="container">
          <div class="stat-row" id="stat-row">
            <div class="stat gold"><small>Credits</small><strong id="stat-credits">—</strong></div>
            <div class="stat"><small>Projects</small><strong id="stat-projects">0</strong></div>
            <div class="stat"><small>Clips made</small><strong id="stat-clips">0</strong></div>
            <div class="stat"><small>Cost per clip</small><strong id="stat-cost">1</strong></div>
          </div>

          <div class="section-head" style="margin-top:36px"><div><h2>Recent projects</h2><p>Pick up where your ideas left off.</p></div><button class="secondary" data-nav="projects">View all</button></div>
          <div class="project-grid" id="dash-projects"></div>
          <div class="empty" id="dash-projects-empty" style="display:none"><span class="empty-icon">▣</span><h3>No projects yet</h3><p>Import a video above to get started.</p></div>

          <div class="section-head" style="margin-top:36px"><div><h2>Recent clips</h2><p>Ready to refine, export, and share.</p></div></div>
          <div class="clip-grid" id="dash-clips"></div>
          <div class="empty" id="dash-clips-empty" style="display:none"><span class="empty-icon">✂</span><h3>No clips yet</h3><p>Your first clips will appear here. Import a video above to start.</p></div>
        </div>
      </section>

'''
s = s[:start] + new_dash + s[end:]

# ── 3) Templates view (caption presets) after settings view ──
marker = '''    </main>'''
templates = '''      <!-- ── Templates (caption styles) ──────────────── -->
      <section class="view" id="view-templates">
        <div class="container">
          <div class="section-head"><div><h2>Caption styles</h2><p>Defaults for new clips. Fine-tune per clip in the editor.</p></div></div>
          <div class="settings-grid" style="grid-template-columns:repeat(4,minmax(0,1fr))" id="template-grid"></div>
        </div>
      </section>
    </main>'''
assert marker in s
s = s.replace(marker, templates, 1)

open(p, "w", encoding="utf-8", newline="").write(s)
print("HTML restructured OK")
