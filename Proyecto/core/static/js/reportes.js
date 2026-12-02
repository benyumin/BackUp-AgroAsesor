// Reportes: el selector de potrero muestra solo los potreros del predio elegido.
(function () {
  const form = document.querySelector('[data-report-filters]');
  if (!form) return;
  const predio = form.querySelector('[data-filter-predio]');
  const potrero = form.querySelector('[data-filter-potrero]');
  if (!predio || !potrero) return;

  function sincronizar() {
    const elegido = predio.value;
    Array.from(potrero.options).forEach((opcion) => {
      if (!opcion.value) return;
      const visible = !elegido || opcion.dataset.predio === elegido;
      opcion.hidden = !visible;
      opcion.disabled = !visible;
    });
    const actual = potrero.selectedOptions[0];
    if (actual && actual.disabled) potrero.value = '';
  }

  // Elegir un potrero de otro predio cambia también el predio.
  potrero.addEventListener('change', () => {
    const opcion = potrero.selectedOptions[0];
    if (opcion && opcion.dataset.predio && predio.value !== opcion.dataset.predio) {
      predio.value = opcion.dataset.predio;
      sincronizar();
    }
  });
  predio.addEventListener('change', sincronizar);
  sincronizar();
})();
