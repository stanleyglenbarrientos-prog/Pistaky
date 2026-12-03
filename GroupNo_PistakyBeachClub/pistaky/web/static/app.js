/* Pistaky Beach Club - small helpers shared by every page (no libraries). */
(function () {
  'use strict';
  var STORE = 'pistaky_orders';

  function loadOrders() { try { return JSON.parse(localStorage.getItem(STORE) || '[]'); } catch (e) { return []; } }
  function saveOrders(list) { try { localStorage.setItem(STORE, JSON.stringify(list.slice(0, 40))); } catch (e) { /* private mode */ } }

  /* ---- order form: live cart and steppers ---- */
  var form = document.getElementById('order-form');
  if (form) {
    var cart = document.getElementById('cart'), total = document.getElementById('total');
    var money = function (n) { return '\u20b1' + n.toLocaleString('en-PH', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); };
    var calc = function () {
      var sum = 0; cart.textContent = '';
      form.querySelectorAll('input[data-price]').forEach(function (input) {
        var qty = parseInt(input.value, 10) || 0;
        if (qty > 0) {
          var line = qty * parseFloat(input.dataset.price); sum += line;
          var li = document.createElement('li'), a = document.createElement('span'), b = document.createElement('span');
          a.textContent = qty + ' \u00d7 ' + input.dataset.name; b.textContent = money(line);
          li.appendChild(a); li.appendChild(b); cart.appendChild(li);
        }
      });
      if (!cart.children.length) { var empty = document.createElement('li'); empty.className = 'muted'; empty.textContent = 'Nothing selected yet.'; cart.appendChild(empty); }
      total.textContent = money(sum);
    };
    form.addEventListener('input', calc);
    form.querySelectorAll('.step').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var input = btn.parentNode.querySelector('input');
        var next = (parseInt(input.value, 10) || 0) + parseInt(btn.dataset.dir, 10);
        input.value = Math.max(0, Math.min(parseInt(input.max, 10) || 99, next)); calc();
      });
    });
    calc();
  }

  /* ---- tracking page: remember this order on this device ---- */
  var mark = document.getElementById('save-order');
  if (mark) {
    var list = loadOrders().filter(function (o) { return o.id !== mark.dataset.id; });
    list.unshift({ id: mark.dataset.id, key: mark.dataset.key, at: Date.now() });
    saveOrders(list);
  }

  /* ---- history page: ask the server for the latest status of saved orders ---- */
  var root = document.getElementById('history-root');
  if (root) {
    var saved = loadOrders(), clear = document.getElementById('clear-history');
    var showEmpty = function (text) { root.textContent = ''; var p = document.createElement('p'); p.className = 'muted'; p.textContent = text; root.appendChild(p); };
    if (!saved.length) { showEmpty('No orders on this device yet. Order something and it will appear here.'); }
    else {
      if (clear) { clear.hidden = false; clear.addEventListener('click', function () { saveOrders([]); showEmpty('History cleared.'); clear.hidden = true; }); }
      var tokens = saved.map(function (o) { return o.id + '.' + o.key; }).join(',');
      fetch('/api/status?o=' + encodeURIComponent(tokens), { credentials: 'same-origin' })
        .then(function (r) { if (!r.ok) throw new Error('bad'); return r.json(); })
        .then(function (cards) {
          if (!cards.length) { showEmpty('We could not find those orders any more.'); return; }
          root.textContent = ''; var grid = document.createElement('div'); grid.className = 'history-list';
          cards.forEach(function (c) {
            var card = document.createElement('div'); card.className = 'history-card';
            var row = document.createElement('div'); row.className = 'row';
            var title = document.createElement('strong'); title.textContent = c.id + ' \u00b7 Table ' + c.table;
            var badge = document.createElement('span'); badge.className = 'badge ' + c.status; badge.textContent = c.status;
            row.appendChild(title); row.appendChild(badge);
            var items = document.createElement('div'); items.textContent = c.items;
            var meta = document.createElement('div'); meta.className = 'muted';
            meta.textContent = c.placed.slice(0, 16) + ' \u00b7 \u20b1' + c.total.toFixed(2) + ' \u00b7 ' + (c.paid ? 'Paid' : (c.method === 'Online' ? 'Awaiting payment' : 'Cash due'));
            var link = document.createElement('a'); link.href = '/track/' + encodeURIComponent(c.id) + '?k=' + encodeURIComponent(c.key); link.textContent = 'Track this order';
            [row, items, meta, link].forEach(function (n) { card.appendChild(n); }); grid.appendChild(card);
          });
          root.appendChild(grid);
        })
        .catch(function () { showEmpty('Could not load your orders. Check your signal and refresh.'); });
    }
  }

  /* ---- staff/owner: show waiting orders in the tab title, beep on a new one ---- */
  var pending = document.body.dataset.pending;
  if (pending !== undefined) {
    var count = parseInt(pending, 10) || 0, before = parseInt(sessionStorage.getItem('pk_pending') || '0', 10);
    if (count > 0) { document.title = '(' + count + ') ' + document.title; }
    if (count > before && window.pkTouched) { try { var ctx = new (window.AudioContext || window.webkitAudioContext)(), osc = ctx.createOscillator(); osc.connect(ctx.destination); osc.frequency.value = 880; osc.start(); osc.stop(ctx.currentTime + 0.25); } catch (e) { /* no sound */ } if (navigator.vibrate) { navigator.vibrate(200); } }
    sessionStorage.setItem('pk_pending', String(count));
    document.addEventListener('click', function () { window.pkTouched = true; sessionStorage.setItem('pk_touched', '1'); }, { once: true });
    if (sessionStorage.getItem('pk_touched')) { window.pkTouched = true; }
  }

  /* ---- install as an app + offline page ---- */
  if ('serviceWorker' in navigator) { window.addEventListener('load', function () { navigator.serviceWorker.register('/sw.js').catch(function () {}); }); }
})();
