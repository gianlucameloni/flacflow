(() => {
  const style = document.createElement('style');
  style.textContent = `
    html .ff-header-inner { padding-left: 94px !important; }
    html .ff-brand { -webkit-user-select:none; }
    html .ff-brand > span { display:none !important; }
    html[data-demo] .ff-brand::after {
      content:'DEMO'; font: 600 10px -apple-system, sans-serif;
      letter-spacing:.065em; padding: 3px 6px; border-radius:6px;
      color:inherit; background:color-mix(in srgb, currentColor 11%, transparent);
    }
    html[data-theme=vetro] .ff-header-inner { padding-left:88px !important; }
    html[data-fullscreen] .ff-header-inner { padding-left:16px !important; }
    @media(min-width:1024px) {
      html[data-theme=archivio] .ff-header-inner { padding:48px 14px 20px !important; }
      html[data-theme=archivio][data-fullscreen] .ff-header-inner { padding-top:20px !important; }
    }
  `;
  document.head.append(style);
  const post = data => window.webkit.messageHandlers.chrome.postMessage(data);
  const root = document.documentElement;
  if (isDemo) root.dataset.demo = 'true';
  window.addEventListener('pageshow', () => post('readMenuBarPlayback'));
  document.addEventListener('click', event => {
    if (event.isTrusted && event.target instanceof HTMLInputElement && event.target.matches('[data-menu-bar-toggle]')) {
      post({menuBarPlayback: event.target.checked});
    }
  }, true);
  let previous = '';
  function layout() {
    const brand = document.querySelector('.ff-brand');
    if (!brand) return;
    const rect = brand.getBoundingClientRect();
    const sidebar = root.dataset.theme === 'archivio' && innerWidth >= 1024;
    const layout = {x:root.dataset.theme === 'vetro' ? 32 : 16,
                    y:sidebar ? 24 : Math.round(rect.top + rect.height/2)};
    const value = JSON.stringify(layout);
    if (previous !== value) { previous = value; post(layout); }
  }
  const resize = new ResizeObserver(layout);
  let current;
  let playback;
  function syncPlayback() {
    const value = document.querySelector('.ff-player-bar')?.dataset.nowPlaying || '';
    if (value !== playback) {
      playback = value;
      post({nowPlaying: value});
    }
  }
  window.addEventListener('pagehide', () => post({nowPlaying: ''}));
  window.addEventListener('pageshow', () => { playback = undefined; syncPlayback(); });
  function refresh(records) {
    syncPlayback();
    if (records?.every(r => r.attributeName === "data-now-playing")) return;
    const brand = document.querySelector('.ff-brand');
    if (brand !== current) {
      resize.disconnect();
      current = brand;
      if (brand) {
        if (isDemo) brand.title = navigator.language.startsWith('it')
          ? 'La demo elimina i dati di prova all’uscita' : 'Demo data is deleted when you quit';
        resize.observe(brand);
        resize.observe(brand.parentElement);
      }
    }
    layout();
  }
  new MutationObserver(refresh).observe(root,{childList:true,subtree:true,attributes:true,attributeFilter:['data-theme','data-fullscreen','data-now-playing']});
  window.addEventListener('resize',layout);
  refresh();
  document.addEventListener('mousedown', e => {
    if (!e.isTrusted || e.button !== 0 || !e.target.closest('.ff-header') ||
        e.target.closest('button,a,input,select,textarea,[role=button],[role=menu],.ff-header-actions,[contenteditable]')) return;
    if (e.clientY > 66 && !e.target.closest('.ff-brand')) return;
    e.preventDefault();
    post('drag');
  },true);
})();
