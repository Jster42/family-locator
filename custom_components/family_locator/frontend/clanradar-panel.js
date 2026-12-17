// Dedicated Home Assistant sidebar page; reuse the installed card and its HA permissions.
class ClanRadarPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode:'open'});
    this.shadowRoot.innerHTML = '<style>:host{display:block;height:100%;min-height:0}.page{height:100%;min-height:0;overflow:auto;box-sizing:border-box}.head{display:flex;align-items:center;gap:8px;padding:8px 12px}.card{height:calc(100% - 56px);min-height:460px} @media(max-width:700px){.card{height:auto;min-height:0}}</style><div class="page"><div class="head"><ha-menu-button></ha-menu-button><span>ClanRadar</span></div><div class="card"></div></div>';
  }
  set hass(value) { this._hass=value; this._update(); }
  set narrow(value) { this._narrow=value; this._update(); }
  connectedCallback() {
    customElements.whenDefined('people-map-card').then(()=>{if(this.isConnected)this._update();});
    this._update();
  }
  _update() {
    const menu=this.shadowRoot.querySelector('ha-menu-button');
    menu.hass=this._hass; menu.narrow=this._narrow;
    if(!this.isConnected||!this._hass||!customElements.get('people-map-card'))return;
    if(!this._card){
      this._card=document.createElement('people-map-card');
      this._card.setConfig({type:'custom:people-map-card',title:'ClanRadar',map_mode:'map',auto_zoom:true,on_person_tap:'trail',hours:24});
      this.shadowRoot.querySelector('.card').append(this._card);
    }
    this._card.hass=this._hass;
  }
}
if(!customElements.get('clanradar-panel'))customElements.define('clanradar-panel',ClanRadarPanel);
