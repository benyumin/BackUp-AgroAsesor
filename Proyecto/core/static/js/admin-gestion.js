/* Panel de administración: casillas para actuar sobre varios registros a la vez y confirmación escrita antes de eliminar.
   Sin JavaScript todo sigue funcionando: el servidor valida lo mismo. */
(function () {
  'use strict';

  function normalizar(valor) {
    return (valor || '').replace(/\s+/g, ' ').trim().toLowerCase();
  }

  function iniciarLote(formulario) {
    var casillas = Array.prototype.slice.call(document.querySelectorAll('[data-lote-casilla]'));
    var todas = document.querySelector('[data-lote-todos]');
    var cuenta = formulario.querySelector('[data-lote-cuenta]');
    var accion = formulario.querySelector('[data-lote-accion]');
    var aplicar = formulario.querySelector('[data-lote-aplicar]');
    if (!casillas.length || !cuenta || !accion || !aplicar) return;

    function marcadas() {
      return casillas.filter(function (casilla) {
        return casilla.checked;
      });
    }

    function actualizar() {
      var total = marcadas().length;
      if (total === 0) cuenta.textContent = 'Marca registros para actuar sobre varios a la vez.';
      else if (total === 1) cuenta.textContent = '1 registro marcado';
      else cuenta.textContent = total + ' registros marcados';
      aplicar.disabled = total === 0 || !accion.value;
      if (todas) {
        todas.checked = total > 0 && total === casillas.length;
        todas.indeterminate = total > 0 && total < casillas.length;
      }
      formulario.classList.toggle('is-activo', total > 0);
    }

    casillas.forEach(function (casilla) {
      casilla.addEventListener('change', actualizar);
    });
    if (todas) {
      todas.addEventListener('change', function () {
        casillas.forEach(function (casilla) {
          casilla.checked = todas.checked;
        });
        actualizar();
      });
    }
    accion.addEventListener('change', actualizar);
    formulario.addEventListener('submit', function (evento) {
      if (aplicar.disabled) evento.preventDefault();
    });
    // Al volver con «Atrás» el navegador restaura las casillas marcadas: se recalcula el contador.
    window.addEventListener('pageshow', function (evento) {
      if (evento.persisted) actualizar();
    });
    actualizar();
  }

  function iniciarConfirmacion(campo) {
    var boton = document.querySelector('[data-confirmar-boton]');
    if (!boton) return;
    var esperado = normalizar(campo.getAttribute('data-confirmar-texto'));

    function actualizar() {
      boton.disabled = normalizar(campo.value) !== esperado;
    }

    campo.addEventListener('input', actualizar);
    actualizar();
    try {
      campo.focus({ preventScroll: true });
    } catch (error) {
      campo.focus();
    }
  }

  var lote = document.querySelector('[data-adm-lote]');
  if (lote) iniciarLote(lote);
  var confirmacion = document.querySelector('[data-confirmar-texto]');
  if (confirmacion) iniciarConfirmacion(confirmacion);
})();
