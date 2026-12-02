/* Utilidades comunes de las calculadoras («Cuánto llevar» y «¿Me alcanza?»).
 *
 * Reúne las funciones que antes estaban repetidas en calc-panel.js, calc-flow.js, tool-flow.js, decisiones.js y
 * calc-resultado.js. No guarda estado ni lee datos propios: todo llega por parámetro.
 * Debe cargarse antes que esos archivos (window.AgroUtils). */
(function () {
  'use strict';

  // Lee un <script type="application/json"> de la página; si falta o no es JSON válido, devuelve `fallback`.
  function readJson(id, fallback) {
    const node = document.getElementById(id);
    if (!node) return fallback;
    try {
      return JSON.parse(node.textContent) || fallback;
    } catch (error) {
      return fallback;
    }
  }

  // Escapa texto para insertarlo en HTML.
  function esc(value) {
    return String(value == null ? '' : value).replace(
      /[&<>"']/g,
      (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char],
    );
  }

  // Solo deja pasar enlaces http(s); cualquier otra cosa (javascript:, vacío, inválido) devuelve ''.
  function safeUrl(value) {
    if (!value) return '';
    try {
      const url = new URL(value, window.location.origin);
      return ['http:', 'https:'].includes(url.protocol) ? url.href : '';
    } catch (error) {
      return '';
    }
  }

  // Número con formato chileno (hasta `digits` decimales, 2 por defecto); '—' si no es un número finito.
  function fmt(value, digits) {
    const number = Number(value);
    if (!Number.isFinite(number)) return '—';
    return number.toLocaleString('es-CL', { maximumFractionDigits: digits === undefined ? 2 : digits });
  }

  // Texto en minúsculas y sin tildes, para buscar.
  function norm(text) {
    return String(text || '')
      .normalize('NFD')
      .replace(/[̀-ͯ]/g, '')
      .toLowerCase()
      .trim();
  }

  // Crea un elemento: h('div', { class: 'x', hidden: true }, hijo, [hijos], 'texto').
  function h(tag, attrs, ...kids) {
    const node = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([key, value]) => {
      if (value === false || value === null || value === undefined) return;
      if (key === 'class') node.className = value;
      else node.setAttribute(key, value === true ? '' : value);
    });
    kids.flat(Infinity).forEach((kid) => {
      if (kid === null || kid === undefined || kid === false) return;
      node.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    });
    return node;
  }

  // Cambia el valor de un <select> y avisa a quien escucha su evento «change».
  function fireChange(select, value) {
    select.value = String(value);
    select.dispatchEvent(new Event('change', { bubbles: true }));
  }

  // Tarjeta de «no hay nada que elegir» con icono, título, texto y botones opcionales.
  function emptyCard(icon, title, text, actions) {
    return h(
      'div',
      { class: 'calc-empty-card' },
      h('span', { class: 'calc-empty-ico', 'aria-hidden': 'true' }, icon),
      h('strong', null, title),
      h('p', null, text),
      actions && actions.length ? h('div', { class: 'calc-empty-actions' }, actions) : null,
    );
  }

  function csrfToken() {
    const input = document.querySelector('[name=csrfmiddlewaretoken]');
    return input ? input.value : '';
  }

  // POST JSON con CSRF a la vista de cálculo; devuelve los datos o lanza Error con un mensaje legible.
  async function postJson(url, payload) {
    const response = await fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken(), Accept: 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!(response.headers.get('Content-Type') || '').includes('application/json')) {
      throw new Error(
        response.redirected
          ? 'Tu sesión expiró. Inicia sesión nuevamente.'
          : 'El servidor devolvió una respuesta inesperada.',
      );
    }
    const data = await response.json();
    if (!response.ok || !data.ok) throw new Error(data.error || 'El servidor no pudo validar el cálculo.');
    return data;
  }

  // Estado en la lista SAG (vigente, histórico o sin registro) con los textos comunes de catalogo-sag.js.
  function sagEstado(item) {
    return window.AgroCatalogoSAG ? window.AgroCatalogoSAG.estado(item) : { key: '', short: '', long: '' };
  }

  // ---------- Reglas de productos fitosanitarios ----------
  const PHYTO = new Set(['herbicide', 'fungicide', 'insecticide']);
  const PHYTO_UNITS = ['kg/ha', 'g/ha', 'L/ha', 'mL/ha'];

  function isPhyto(item) {
    return Boolean(item) && PHYTO.has(item.category);
  }
  function belongsToCrop(item, crop) {
    if (!crop) return !item.cropId && !item.crop;
    return !item.cropId ? !item.crop || item.crop === crop.name : String(item.cropId) === String(crop.id);
  }
  // Fitosanitario con uso verificado para ese cultivo y una unidad de dosis admitida.
  function verifiedPhytoFor(item, crop) {
    return (
      item.verifiedUse === true &&
      crop &&
      item.crop === crop.name &&
      Array.isArray(item.authorizedCrops) &&
      item.authorizedCrops.includes(crop.name) &&
      PHYTO_UNITS.includes(item.unit)
    );
  }
  // Datos que faltan para poder calcular con el producto (lista de textos).
  function missingData(item, crop) {
    const missing = [];
    if (item.verificationStatus !== 'verified') missing.push('verificación del producto con fuente');
    if (item.dose === null || item.dose === undefined) missing.push('dosis por hectárea');
    else if (!item.doseVerified) missing.push('verificación de la dosis (fuente, URL y fecha)');
    if (!item.unit) missing.push('unidad de la dosis');
    if (isPhyto(item)) {
      if (!item.sagRegistration) missing.push('número de autorización SAG');
      if (!item.labelUrl) missing.push('etiqueta autorizada');
      if (!crop || !(item.authorizedCrops || []).includes(crop.name)) missing.push('cultivo autorizado en etiqueta');
      if (!(item.controlTargets || []).length) missing.push('objetivo de control');
    }
    return missing;
  }

  window.AgroUtils = {
    readJson,
    esc,
    safeUrl,
    fmt,
    norm,
    h,
    fireChange,
    emptyCard,
    csrfToken,
    postJson,
    sagEstado,
    PHYTO,
    PHYTO_UNITS,
    isPhyto,
    belongsToCrop,
    verifiedPhytoFor,
    missingData,
  };
})();
