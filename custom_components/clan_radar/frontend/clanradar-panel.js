// Dedicated Home Assistant page, sized against the actual viewport rather than an indefinite parent height.
class ClanRadarPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode:'open'});
    this.shadowRoot.innerHTML = `<style>
      :host{display:block;width:100%;min-width:0;background:#070d18;color:#e8f4ff}
      .page{width:100%;min-width:0;box-sizing:border-box;min-height:var(--panel-height,100dvh)}
      .head{height:48px;display:flex;align-items:center;gap:8px;padding:0 12px;box-sizing:border-box;background:var(--app-header-background-color,#101827);color:var(--app-header-text-color,#e8f4ff)}
      .head ha-menu-button{flex:none}
      .head span{font-size:18px;font-weight:500}
      .card{min-width:0;width:100%;--clanradar-page-height:calc(var(--panel-height,100dvh) - 48px)}
      people-map-card{display:block;width:100%;min-width:0}
      @media(max-width:780px){.page{min-height:0}.head{height:44px}.card{--clanradar-page-height:calc(100dvh - 44px)}}
    </style><div class="page"><div class="head"><ha-menu-button></ha-menu-button><span>ClanRadar</span></div><div class="card"></div></div>`;
    this._resize=()=>{const top=Math.max(0,this.getBoundingClientRect().top);this.style.setProperty('--panel-height',Math.max(0,(window.visualViewport?.height||window.innerHeight)-top)+'px');};
  }
  set hass(value) { this._hass=value; this._update(); }
  set narrow(value) { this._narrow=value; this._update(); }
  connectedCallback() {
    window.addEventListener('resize',this._resize);
    window.visualViewport?.addEventListener('resize',this._resize);
    this._resize();
    customElements.whenDefined('people-map-card').then(()=>{if(this.isConnected)this._update();});
    this._update();
  }
  disconnectedCallback(){
    window.removeEventListener('resize',this._resize);
    window.visualViewport?.removeEventListener('resize',this._resize);
  }
  _update() {
    const menu=this.shadowRoot.querySelector('ha-menu-button');
    menu.hass=this._hass; menu.narrow=this._narrow;
    if(!this.isConnected||!this._hass||!customElements.get('people-map-card'))return;
    if(!this._card){
      this._card=document.createElement('people-map-card');
      this._card.setConfig({type:'custom:people-map-card',title:'ClanRadar',full_page:true,map_mode:'map',auto_zoom:true,on_person_tap:'follow',hours:24});
      this.shadowRoot.querySelector('.card').append(this._card);
      requestAnimationFrame(this._resize);
    }
    this._card.hass=this._hass;
  }
}
if(!customElements.get('clanradar-panel'))customElements.define('clanradar-panel',ClanRadarPanel);
