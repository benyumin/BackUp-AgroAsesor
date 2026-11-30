/* «Completar planificación» (temporada_form.html).
   Ayudas en pantalla para que los campos tengan sentido entre sí: variedades del cultivo, nombre de la primera fecha
   según el cultivo, temporada agrícola propuesta desde la fecha de siembra, ciclo previsto, aviso del estado y avance
   de la planificación. Todo es orientación: las validaciones y el guardado siguen en el servidor
   (TemporadaCultivo.clean), así que sin JavaScript el formulario sigue funcionando. */
(function () {
    'use strict';

    var formulario = document.getElementById('season-form');
    if (!formulario) return;

    function leerJson(id) {
        var nodo = document.getElementById(id);
        if (!nodo) return {};
        try {
            return JSON.parse(nodo.textContent || '{}') || {};
        } catch (error) {
            return {};
        }
    }

    var variedades = leerJson('variedades-por-cultivo');
    var etiquetasSiembra = leerJson('etiquetas-siembra');

    var cultivo = document.getElementById('id_cultivo');
    var variedad = document.getElementById('id_variedad');
    var temporada = document.getElementById('id_temporada_agricola');
    var siembra = document.getElementById('id_fecha_siembra');
    var cosecha = document.getElementById('id_fecha_cosecha');
    var estado = document.getElementById('id_estado');
    if (!cultivo || !variedad || !temporada || !siembra || !cosecha || !estado) return;

    var listaVariedades = document.getElementById('variedad-opciones');
    var cajaVariedades = document.querySelector('[data-variety-chips]');
    var botonesVariedades = cajaVariedades ? cajaVariedades.querySelector('.season-varieties-list') : null;
    var notaTemporada = document.querySelector('[data-season-note]');
    var notaEstado = document.querySelector('[data-estado-note]');
    var notaCiclo = document.querySelector('[data-cycle]');
    var tarjetaPlan = document.querySelector('[data-plan-card]');

    var FECHA = /^(\d{4})-(\d{2})-(\d{2})$/;
    var MAX_BOTONES = 8;

    /* ---------- Fechas ---------- */
    function aUtc(iso) {
        var partes = FECHA.exec(iso || '');
        return partes ? Date.UTC(+partes[1], +partes[2] - 1, +partes[3]) : null;
    }

    function verFecha(iso) {
        var partes = FECHA.exec(iso || '');
        return partes ? partes[3] + '/' + partes[2] + '/' + partes[1] : '';
    }

    function hoyIso() {
        var dia = new Date();
        function dos(numero) {
            return (numero < 10 ? '0' : '') + numero;
        }
        return dia.getFullYear() + '-' + dos(dia.getMonth() + 1) + '-' + dos(dia.getDate());
    }

    /* Misma regla que agricultural_season_for (core/seasons.py): la temporada agrícola va de julio a junio. */
    function temporadaDe(iso) {
        var partes = FECHA.exec(iso || '');
        if (!partes || +partes[1] < 1900) return '';
        var inicio = +partes[2] >= 7 ? +partes[1] : +partes[1] - 1;
        return inicio + '-' + (inicio + 1);
    }

    function unir(items) {
        if (items.length < 2) return items.join('');
        return items.slice(0, -1).join(', ') + ' y ' + items[items.length - 1];
    }

    /* ---------- Nombre de la primera fecha (siembra, plantación o siembra o trasplante) ---------- */
    var etiquetaSiembra = 'Fecha de siembra';

    function actualizarEtiqueta() {
        etiquetaSiembra = etiquetasSiembra[cultivo.value] || 'Fecha de siembra';
        var rotulo = document.querySelector('label[for="id_fecha_siembra"]');
        if (rotulo) {
            if (rotulo.firstChild && rotulo.firstChild.nodeType === 3) rotulo.firstChild.nodeValue = etiquetaSiembra;
            else rotulo.textContent = etiquetaSiembra;
        }
        var paso = document.querySelector('[data-step-label]');
        if (paso) paso.textContent = etiquetaSiembra;
    }

    function laFecha() {
        return 'la ' + etiquetaSiembra.toLowerCase();
    }

    /* ---------- Variedades del cultivo: botones (máximo 8) y lista desplegable del campo ---------- */
    function pintarVariedades() {
        var nombres = variedades[cultivo.value] || [];
        if (listaVariedades) listaVariedades.replaceChildren();
        if (botonesVariedades) botonesVariedades.replaceChildren();
        nombres.forEach(function (nombre, i) {
            if (listaVariedades) listaVariedades.append(new Option(nombre, nombre));
            if (!botonesVariedades || i >= MAX_BOTONES) return;
            var boton = document.createElement('button');
            boton.type = 'button';
            boton.className = 'season-variety-chip';
            boton.textContent = nombre;
            boton.setAttribute('aria-pressed', String(variedad.value === nombre));
            boton.addEventListener('click', function () {
                variedad.value = nombre;
                pintarVariedades();
                actualizarPlan();
            });
            botonesVariedades.append(boton);
        });
        if (botonesVariedades && nombres.length > MAX_BOTONES) {
            var mas = document.createElement('small');
            mas.textContent = 'y ' + (nombres.length - MAX_BOTONES) + ' más al escribir en el campo';
            botonesVariedades.append(mas);
        }
        if (cajaVariedades) cajaVariedades.hidden = nombres.length === 0;
    }

    /* ---------- Temporada agrícola: sigue a la fecha de siembra mientras no se haya escrito otra a mano ---------- */
    var ultimaSugerida = temporadaDe(siembra.value);

    function proponerTemporada() {
        var nueva = temporadaDe(siembra.value);
        var actual = temporada.value.trim();
        if (nueva && (actual === '' || actual === ultimaSugerida)) {
            temporada.value = nueva;
            ultimaSugerida = nueva;
        }
    }

    function notaDeTemporada() {
        if (!notaTemporada) return;
        var implicita = temporadaDe(siembra.value);
        var actual = temporada.value.trim();
        notaTemporada.replaceChildren();
        if (!implicita) {
            notaTemporada.append('La temporada agrícola va de julio a junio y se propone según ' + laFecha() + '.');
            return;
        }
        if (actual === implicita) {
            notaTemporada.append('Coincide con ' + laFecha() + ' (temporada de julio a junio).');
            return;
        }
        var aviso = document.createElement('span');
        aviso.className = 'season-nudge';
        aviso.append('Según ' + laFecha() + ' corresponde a la temporada ' + implicita + ' (de julio a junio). ');
        var usar = document.createElement('button');
        usar.type = 'button';
        usar.className = 'season-link-button';
        usar.textContent = 'Usar ' + implicita;
        usar.addEventListener('click', function () {
            temporada.value = implicita;
            ultimaSugerida = implicita;
            notaDeTemporada();
        });
        aviso.append(usar);
        notaTemporada.append(aviso);
    }

    /* ---------- Ciclo previsto entre las dos fechas ---------- */
    function notaDeCiclo() {
        if (!notaCiclo) return;
        var desde = aUtc(siembra.value);
        var hasta = aUtc(cosecha.value);
        if (desde === null || hasta === null) {
            notaCiclo.hidden = true;
            return;
        }
        var dias = Math.round((hasta - desde) / 86400000);
        var envoltorio = cosecha.closest('.field');
        if (dias < 0 && envoltorio && envoltorio.classList.contains('has-error')) {
            // El servidor ya dejó el mismo aviso bajo el campo: no se repite.
            notaCiclo.hidden = true;
            return;
        }
        notaCiclo.hidden = false;
        notaCiclo.classList.toggle('is-error', dias < 0);
        if (dias < 0) {
            notaCiclo.textContent = 'La fecha de cosecha no puede ser anterior a ' + laFecha() + '.';
            return;
        }
        var texto = 'Ciclo previsto: ' + (dias === 0 ? 'el mismo día' : dias + (dias === 1 ? ' día' : ' días'));
        if (dias >= 730) texto += ' (unos ' + Math.round(dias / 365.25) + ' años)';
        else if (dias >= 60) texto += ' (unos ' + Math.round(dias / 30.44) + ' meses)';
        notaCiclo.textContent = texto + '.';
    }

    /* ---------- Estado: qué significa, qué fecha pide y avisos si no calza con las fechas ---------- */
    function textoDeEstado(valor) {
        if (valor === 'planned') return 'Todavía no se siembra: las fechas son las previstas.';
        if (valor === 'sown') return 'Ya está en el terreno. Requiere ' + laFecha() + '.';
        if (valor === 'harvested') return 'Ya se cosechó. Requiere la fecha de cosecha.';
        if (valor === 'closed') return 'Temporada terminada: queda como historial.';
        return '';
    }

    function marcarObligatorio(campo, activo) {
        var envoltorio = campo.closest('.field');
        if (envoltorio) envoltorio.classList.toggle('is-required', activo);
        campo.setAttribute('aria-required', activo ? 'true' : 'false');
    }

    function notaDeEstado() {
        var valor = estado.value;
        marcarObligatorio(siembra, valor === 'sown');
        marcarObligatorio(cosecha, valor === 'harvested');
        if (!notaEstado) return;
        var hoy = hoyIso();
        var aviso = '';
        if (valor === 'planned' || valor === 'sown') {
            if (cosecha.value && cosecha.value <= hoy) {
                aviso = 'La fecha de cosecha ya pasó. Si ya se hizo, elige «Cosechada».';
            } else if (valor === 'planned' && siembra.value && siembra.value <= hoy) {
                aviso = 'La ' + etiquetaSiembra.toLowerCase() + ' ya pasó. Si ya se hizo, elige «Sembrada».';
            }
        }
        notaEstado.replaceChildren();
        notaEstado.append(textoDeEstado(valor));
        if (aviso) {
            var parrafo = document.createElement('span');
            parrafo.className = 'season-nudge';
            parrafo.textContent = aviso;
            notaEstado.append(parrafo);
        }
    }

    /* ---------- Avance de la planificación (los mismos tres pasos que la ficha del predio) ---------- */
    function actualizarPlan() {
        if (!tarjetaPlan) return;
        var hayCultivo = cultivo.value !== '';
        // Una cosecha anterior a la siembra no cuenta como paso hecho: el servidor tampoco la guardaría.
        var ordenOk = !(siembra.value && cosecha.value && cosecha.value < siembra.value);
        var hechos = [hayCultivo, hayCultivo && siembra.value !== '', hayCultivo && cosecha.value !== '' && ordenOk];
        var total = hechos.filter(Boolean).length;
        var nombre = hayCultivo && cultivo.selectedIndex >= 0 ? cultivo.options[cultivo.selectedIndex].text : '';
        var textos = [
            hayCultivo ? nombre + (variedad.value.trim() ? ' · ' + variedad.value.trim() : '') : 'Sin elegir',
            siembra.value ? verFecha(siembra.value) : 'Sin fecha',
            cosecha.value ? verFecha(cosecha.value) + (ordenOk ? '' : ' · revísala') : 'Sin fecha'
        ];
        tarjetaPlan.hidden = false;
        tarjetaPlan.querySelectorAll('.plan-meter-bar i').forEach(function (barra, i) {
            barra.classList.toggle('on', Boolean(hechos[i]));
        });
        var contador = tarjetaPlan.querySelector('[data-plan-count]');
        if (contador) contador.textContent = total + ' de 3';
        tarjetaPlan.querySelectorAll('[data-step]').forEach(function (paso, i) {
            paso.classList.toggle('is-done', Boolean(hechos[i]));
            var detalle = paso.querySelector('small');
            if (detalle) detalle.textContent = textos[i];
        });
        var nota = tarjetaPlan.querySelector('[data-plan-note]');
        if (!nota) return;
        var faltan = [];
        if (!hechos[0]) faltan.push('el cultivo');
        if (!hechos[1]) faltan.push(laFecha());
        if (!hechos[2]) faltan.push('la fecha de cosecha');
        nota.classList.toggle('is-complete', faltan.length === 0 && ordenOk);
        if (!ordenOk) {
            nota.textContent = 'Revisa las fechas: la cosecha no puede ser anterior a ' + laFecha() + '.';
        } else if (faltan.length === 0) {
            nota.textContent = 'Planificación completa: al guardar podrás calcular semillas.';
        } else {
            nota.textContent = (faltan.length === 1 ? 'Falta ' : 'Faltan ') + unir(faltan) + ' para completar la planificación.';
        }
    }

    function refrescar() {
        notaDeTemporada();
        notaDeCiclo();
        notaDeEstado();
        actualizarPlan();
    }

    function alCambiarSiembra() {
        proponerTemporada();
        refrescar();
    }

    cultivo.addEventListener('change', function () {
        actualizarEtiqueta();
        pintarVariedades();
        refrescar();
    });
    variedad.addEventListener('input', function () {
        pintarVariedades();
        actualizarPlan();
    });
    siembra.addEventListener('input', alCambiarSiembra);
    siembra.addEventListener('change', alCambiarSiembra);
    cosecha.addEventListener('input', refrescar);
    cosecha.addEventListener('change', refrescar);
    temporada.addEventListener('input', notaDeTemporada);
    estado.addEventListener('change', notaDeEstado);

    actualizarEtiqueta();
    pintarVariedades();
    refrescar();

    /* Tras un envío con errores, el cursor va al primer campo que hay que corregir. */
    var conError = formulario.querySelector(
        '.field.has-error input, .field.has-error select, .field.has-error textarea'
    );
    if (conError) conError.focus();
})();
