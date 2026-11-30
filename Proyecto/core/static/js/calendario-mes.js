/* Calendario de mes: al tocar un día se muestra lo de ese día sin recargar la página.
   Sin JavaScript cada día sigue siendo un enlace normal (?mes=…&dia=…) y la página muestra el mismo panel. */
(function () {
  'use strict';

  var grid = document.querySelector('[data-cal-grid]');
  if (!grid) return;

  function elegir(iso, celda) {
    var panel = document.getElementById('dia-' + iso);
    if (!panel) return false;
    document.querySelectorAll('.cal-panel').forEach(function (otro) {
      otro.hidden = otro !== panel;
    });
    grid.querySelectorAll('.cal-dia.is-selected').forEach(function (marcada) {
      marcada.classList.remove('is-selected');
    });
    celda.classList.add('is-selected');
    try {
      var url = new URL(window.location.href);
      url.searchParams.set('dia', iso);
      url.hash = '';
      window.history.replaceState(null, '', url.toString());
    } catch (error) {
      /* la dirección no se actualiza, pero el panel ya cambió */
    }
    return true;
  }

  grid.addEventListener('click', function (event) {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    var celda = event.target.closest('a.cal-dia[data-dia]');
    if (!celda || !grid.contains(celda)) return;
    if (!elegir(celda.getAttribute('data-dia'), celda)) return;
    event.preventDefault();
    // En el celular el detalle queda debajo del mes: se baja hasta él para que se vea lo que se tocó.
    if (window.matchMedia && window.matchMedia('(max-width: 900px)').matches) {
      var detalle = document.getElementById('detalle-del-dia');
      if (detalle && detalle.scrollIntoView) detalle.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  });
})();
