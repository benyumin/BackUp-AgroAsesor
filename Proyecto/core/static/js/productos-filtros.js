/* Catálogo en el celular: los filtros secundarios llegan plegados para que los productos se vean primero
   (si hay filtros aplicados quedan abiertos, para que se vea qué está filtrando la lista) y la fila de
   categorías se desliza hasta la categoría elegida. */
(function () {
  'use strict';
  if (!window.matchMedia('(max-width: 700px)').matches) return;
  var fold = document.querySelector('[data-filtros-movil]');
  if (fold && !fold.hasAttribute('data-activos')) fold.open = false;
  var strip = document.querySelector('.category-strip');
  var active = strip && strip.querySelector('.is-active');
  if (active) strip.scrollLeft = Math.max(0, active.offsetLeft - strip.offsetLeft - 8);
})();
